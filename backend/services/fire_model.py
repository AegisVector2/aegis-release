# The wildfire segmentation network (ResNet34 + ASPP + attention U-Net).
# Copied from the training notebook. The layer names must stay the same,
# otherwise the saved weights (sen2fire_boundary_unet.pt) will not load.

import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision.models import resnet34


class ASPP(nn.Module):
    def __init__(self, in_c, out_c, rates=(1, 2, 4, 8)):
        super().__init__()
        self.branches = nn.ModuleList()
        for r in rates:
            if r == 1:
                kernel = 1
                padding = 0
            else:
                kernel = 3
                padding = r
            self.branches.append(nn.Sequential(
                nn.Conv2d(in_c, out_c, kernel, padding=padding, dilation=r, bias=False),
                nn.BatchNorm2d(out_c),
                nn.SiLU(inplace=True),
            ))
        self.global_pool = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Conv2d(in_c, out_c, 1, bias=False),
            nn.BatchNorm2d(out_c),
            nn.SiLU(inplace=True),
        )
        self.proj = nn.Sequential(
            nn.Conv2d(out_c * (len(rates) + 1), out_c, 1, bias=False),
            nn.BatchNorm2d(out_c),
            nn.SiLU(inplace=True),
            nn.Dropout2d(0.2),
        )

    def forward(self, x):
        h, w = x.shape[2:]
        outputs = []
        for branch in self.branches:
            outputs.append(branch(x))
        pooled = self.global_pool(x)
        pooled = F.interpolate(pooled, size=(h, w), mode="bilinear", align_corners=False)
        outputs.append(pooled)
        return self.proj(torch.cat(outputs, dim=1))


class AttentionGate(nn.Module):
    def __init__(self, g_ch, x_ch, inter_ch):
        super().__init__()
        self.Wg = nn.Sequential(nn.Conv2d(g_ch, inter_ch, 1, bias=False), nn.BatchNorm2d(inter_ch))
        self.Wx = nn.Sequential(nn.Conv2d(x_ch, inter_ch, 1, bias=False), nn.BatchNorm2d(inter_ch))
        self.psi = nn.Sequential(nn.SiLU(inplace=True), nn.Conv2d(inter_ch, 1, 1), nn.Sigmoid())

    def forward(self, g, x):
        attention = self.psi(self.Wg(g) + self.Wx(x))
        return x * attention


class DecoderBlock(nn.Module):
    def __init__(self, in_c, skip_c, out_c):
        super().__init__()
        self.att = AttentionGate(in_c, skip_c, max(out_c // 2, 16))
        self.conv = nn.Sequential(
            nn.Conv2d(in_c + skip_c, out_c, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_c),
            nn.SiLU(inplace=True),
            nn.Conv2d(out_c, out_c, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_c),
            nn.SiLU(inplace=True),
        )

    def forward(self, x, skip):
        x = F.interpolate(x, size=skip.shape[2:], mode="bilinear", align_corners=False)
        skip = self.att(x, skip)
        return self.conv(torch.cat([x, skip], dim=1))


class WildfireResNet34ASPPUNet(nn.Module):
    def __init__(self, in_ch=15):
        super().__init__()
        # no pretrained weights here, they come from the checkpoint
        backbone = resnet34(weights=None)
        first_conv = nn.Conv2d(in_ch, 64, kernel_size=7, stride=2, padding=3, bias=False)
        self.stem = nn.Sequential(first_conv, backbone.bn1, backbone.relu)
        self.maxpool = backbone.maxpool
        self.enc1 = backbone.layer1
        self.enc2 = backbone.layer2
        self.enc3 = backbone.layer3
        self.enc4 = backbone.layer4

        self.aspp = ASPP(512, 256)
        self.dec3 = DecoderBlock(256, 256, 192)
        self.dec2 = DecoderBlock(192, 128, 128)
        self.dec1 = DecoderBlock(128, 64, 64)
        self.dec0 = DecoderBlock(64, 64, 48)

        self.head = nn.Sequential(
            nn.Conv2d(48, 32, 3, padding=1, bias=False),
            nn.BatchNorm2d(32),
            nn.SiLU(inplace=True),
            nn.Conv2d(32, 1, 1),
        )

    def forward(self, x):
        h, w = x.shape[2:]
        s0 = self.stem(x)
        e1 = self.enc1(self.maxpool(s0))
        e2 = self.enc2(e1)
        e3 = self.enc3(e2)
        e4 = self.enc4(e3)

        b = self.aspp(e4)
        d3 = self.dec3(b, e3)
        d2 = self.dec2(d3, e2)
        d1 = self.dec1(d2, e1)
        d0 = self.dec0(d1, s0)

        out = self.head(d0)
        return F.interpolate(out, size=(h, w), mode="bilinear", align_corners=False)

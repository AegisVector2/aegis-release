import * as THREE from "https://cdn.jsdelivr.net/npm/three@0.169.0/build/three.module.min.js";

// Procedurally-built lattice radio tower (no external model/licensing
// dependency) — a MapLibre custom WebGL layer rendered with Three.js.
// Replaces the earlier flat fill-extrusion "block" markers: these are
// genuine 3D meshes (tapered lattice legs, cross-bracing, mast, antenna
// panels, a status-coloured beacon) instead of an extruded square.
//
// Positioning follows MapLibre's standard Three.js custom-layer recipe
// (MercatorCoordinate + a world matrix per model, shared camera matrix from
// args.defaultProjectionData.mainMatrix — see maplibre-gl-js's own
// test/examples/add-a-3d-model-with-babylonjs.html for the matrix field
// name, confirmed current as of MapLibre GL JS 5.x).

const STEEL_COLOR = 0x9aa5b8;

function cylinderBetween(p1, p2, radius, material) {
  const dir = new THREE.Vector3().subVectors(p2, p1);
  const length = dir.length();
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, length, 6), material);
  mesh.position.copy(new THREE.Vector3().addVectors(p1, p2).multiplyScalar(0.5));
  mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.clone().normalize());
  return mesh;
}

function buildTowerMesh(heightMeters, beaconColorHex) {
  const group = new THREE.Group();
  const steelMat = new THREE.MeshStandardMaterial({ color: STEEL_COLOR, metalness: 0.5, roughness: 0.5 });
  // Unlit — the beacon is a status indicator, not a physical lit object, so
  // it should always show its exact colour regardless of scene lighting.
  const beaconMat = new THREE.MeshBasicMaterial({ color: beaconColorHex });

  const legHeight = heightMeters * 0.74;
  const baseRadius = Math.max(3.2, heightMeters * 0.065);
  const apexRadius = baseRadius * 0.1;
  const legCount = 4;
  const legThickness = Math.max(0.55, heightMeters * 0.015);
  const braceThickness = legThickness * 0.55;

  const legBase = [];
  const legApex = [];
  for (let i = 0; i < legCount; i++) {
    const angle = (i / legCount) * Math.PI * 2 + Math.PI / 4;
    legBase.push(new THREE.Vector3(Math.cos(angle) * baseRadius, 0, Math.sin(angle) * baseRadius));
    legApex.push(new THREE.Vector3(Math.cos(angle) * apexRadius, legHeight, Math.sin(angle) * apexRadius));
  }
  const legPointAt = (i, t) => new THREE.Vector3().lerpVectors(legBase[i], legApex[i], t);

  for (let i = 0; i < legCount; i++) {
    group.add(cylinderBetween(legBase[i], legApex[i], legThickness, steelMat));
  }

  const levels = 5;
  for (let lvl = 1; lvl < levels; lvl++) {
    const t0 = (lvl - 1) / levels;
    const t1 = lvl / levels;
    for (let i = 0; i < legCount; i++) {
      const j = (i + 1) % legCount;
      const a0 = legPointAt(i, t0);
      const a1 = legPointAt(i, t1);
      const b0 = legPointAt(j, t0);
      const b1 = legPointAt(j, t1);
      group.add(cylinderBetween(a1, b1, braceThickness, steelMat)); // horizontal ring
      group.add(cylinderBetween(a0, b1, braceThickness * 0.85, steelMat)); // diagonal X
      group.add(cylinderBetween(b0, a1, braceThickness * 0.85, steelMat)); // diagonal X
    }
  }

  const mastHeight = heightMeters - legHeight;
  const mast = new THREE.Mesh(
    new THREE.CylinderGeometry(legThickness * 0.45, legThickness * 0.7, mastHeight, 6),
    steelMat
  );
  mast.position.y = legHeight + mastHeight / 2;
  group.add(mast);

  const panelW = baseRadius * 0.16;
  const panelH = mastHeight * 0.3;
  const panelOffset = apexRadius + panelW * 0.7;
  for (let i = 0; i < 3; i++) {
    const angle = (i / 3) * Math.PI * 2;
    const panel = new THREE.Mesh(new THREE.BoxGeometry(panelW, panelH, legThickness * 0.5), steelMat);
    panel.position.set(Math.cos(angle) * panelOffset, legHeight + mastHeight * 0.35, Math.sin(angle) * panelOffset);
    panel.rotation.y = -angle;
    group.add(panel);
    group.add(
      cylinderBetween(
        new THREE.Vector3(0, legHeight + mastHeight * 0.35, 0),
        new THREE.Vector3(Math.cos(angle) * panelOffset, legHeight + mastHeight * 0.35, Math.sin(angle) * panelOffset),
        legThickness * 0.18,
        steelMat
      )
    );
  }

  const dish = new THREE.Mesh(new THREE.CylinderGeometry(baseRadius * 0.22, baseRadius * 0.22, legThickness * 0.4, 16), steelMat);
  dish.rotation.z = Math.PI / 2;
  dish.position.set(apexRadius + baseRadius * 0.15, legHeight + mastHeight * 0.12, 0);
  group.add(dish);

  const beaconRadius = Math.max(1.1, heightMeters * 0.024);
  const beacon = new THREE.Mesh(new THREE.SphereGeometry(beaconRadius, 12, 10), beaconMat);
  beacon.position.y = heightMeters + beaconRadius;
  group.add(beacon);
  group.userData.beacon = beacon;

  return group;
}

export function createTowerLayer(id) {
  let scene, camera, renderer, map;
  let hasProjection = false;
  const towerGroups = new Map(); // asset id -> THREE.Group

  function worldMatrixFor(lon, lat) {
    const mc = maplibregl.MercatorCoordinate.fromLngLat([lon, lat], 0);
    const scale = mc.meterInMercatorCoordinateUnits();
    return new THREE.Matrix4()
      .makeTranslation(mc.x, mc.y, mc.z)
      .scale(new THREE.Vector3(scale, -scale, scale))
      .multiply(new THREE.Matrix4().makeRotationX(Math.PI / 2));
  }

  return {
    id,
    type: "custom",
    renderingMode: "3d",

    onAdd(mapInstance, gl) {
      map = mapInstance;
      camera = new THREE.Camera();
      scene = new THREE.Scene();

      const light1 = new THREE.DirectionalLight(0xffffff, 1.1);
      light1.position.set(0, -70, 100).normalize();
      scene.add(light1);
      const light2 = new THREE.DirectionalLight(0xffffff, 0.6);
      light2.position.set(0, 70, 100).normalize();
      scene.add(light2);
      scene.add(new THREE.AmbientLight(0xffffff, 0.35));

      renderer = new THREE.WebGLRenderer({ canvas: map.getCanvas(), context: gl, antialias: true });
      renderer.autoClear = false;
    },

    // assets: [{id, coordinates:[lon,lat]}], heightFor(asset) -> metres,
    // colorFor(asset) -> "#rrggbb". Rebuilds every tower mesh — fine at the
    // asset counts this dashboard deals with (a handful, not hundreds).
    setTowers(assets, heightFor, colorFor) {
      for (const group of towerGroups.values()) {
        scene.remove(group);
        const materials = new Set();
        for (const mesh of group.children) {
          mesh.geometry.dispose();
          materials.add(mesh.material);
        }
        for (const material of materials) material.dispose();
      }
      towerGroups.clear();

      for (const asset of assets) {
        const [lon, lat] = asset.coordinates;
        const height = heightFor(asset);
        const group = buildTowerMesh(height, colorFor(asset));
        group.matrixAutoUpdate = false;
        group.matrix.copy(worldMatrixFor(lon, lat));
        scene.add(group);
        towerGroups.set(asset.id, group);
      }
      map.triggerRepaint();
    },

    projectBeacon(id) {
      const group = towerGroups.get(id);
      if (!group || !hasProjection) return;
      const beacon = group.userData.beacon;
      const position = beacon.position.clone().applyMatrix4(group.matrix).applyMatrix4(camera.projectionMatrix);
      const canvas = map.getCanvas();
      return { x: (position.x + 1) * canvas.clientWidth / 2, y: (1 - position.y) * canvas.clientHeight / 2 };
    },

    render(gl, args) {
      if (!towerGroups.size) return;
      camera.projectionMatrix.fromArray(args.defaultProjectionData.mainMatrix);
      hasProjection = true;
      renderer.resetState();
      renderer.render(scene, camera);
    },
  };
}

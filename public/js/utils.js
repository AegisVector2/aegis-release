// small helper functions used by the demo scripts

// creates an element with some text and a css class
export function makeEl(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) {
    element.textContent = text;
  }
  if (className) {
    element.className = className;
  }
  return element;
}

// number with thousands separator, "—" if there is no value
export function fmt(value, digits) {
  if (digits === undefined) {
    digits = 2;
  }
  if (typeof value === "number") {
    return value.toLocaleString("en", { maximumFractionDigits: digits });
  }
  if (value === null || value === undefined) {
    return "—";
  }
  return value;
}

// 0.25 -> "25%"
export function pct(value, digits) {
  if (value === null || value === undefined) {
    return "—";
  }
  return fmt(value * 100, digits) + "%";
}

// a list of label / value rows
export function makeRows(rows) {
  const list = document.createElement("dl");
  for (const row of rows) {
    const div = makeEl("div", null, "kv-row");
    div.append(makeEl("dt", row[0]), makeEl("dd", row[1]));
    list.append(div);
  }
  return list;
}

// builds a maplibre "match" expression from an object like { Low: "#16a34a", High: "#f97316" }
export function matchExpression(valueExpression, table, fallback) {
  const expression = ["match", valueExpression];
  for (const key in table) {
    expression.push(key);
    expression.push(table[key]);
  }
  expression.push(fallback);
  return expression;
}

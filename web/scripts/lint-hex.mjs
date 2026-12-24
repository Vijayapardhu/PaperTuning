import fs from "fs";
import path from "path";

const root = path.join(process.cwd(), "src");
const files = [];

function walk(dir: string) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(p);
    else if (entry.isFile() && /\.(tsx|ts|css)$/.test(entry.name)) files.push(p);
  }
}

walk(root);

let bad = 0;
for (const f of files) {
  if (f.includes("styles/tokens.css") || f.includes("styles\\tokens.css") || f.includes("app/globals.css") || f.includes("app\\globals.css")) continue;
  const content = fs.readFileSync(f, "utf8");
  const matches = content.match(/#[0-9a-fA-F]{3,8}\b/g);
  if (matches) {
    console.log("HEX in " + f + ": " + matches.join(", "));
    bad += matches.length;
  }
}

if (bad > 0) {
  console.error(
    "\n" +
      bad +
      " raw hex color(s) found outside tokens.css/globals.css. Use CSS variables instead.",
  );
  process.exit(1);
}
console.log("No raw hex colors found outside tokens.css.");

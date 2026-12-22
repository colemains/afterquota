// Assemble a clean unpacked extension, excluding development dependencies.
const fs = require("node:fs");
const path = require("node:path");
const root = __dirname;
const inputs = [
  "manifest.json",
  "guard.js",
  "popup.html",
  "popup.css",
  "popup.js",
  "queue.js",
  "reset.js",
  "worker.js",
  "README.md",
];
const manifest = require("./manifest.json");
if (manifest.version_name !== require("./package.json").version)
  throw Error("Manifest and package versions differ");
const output = path.join(root, "dist");
fs.mkdirSync(output, { recursive: true });
for (const name of inputs) fs.copyFileSync(path.join(root, name), path.join(output, name));
fs.copyFileSync(path.join(root, "..", "LICENSE"), path.join(output, "LICENSE"));
console.log("Load the unpacked extension from", output);

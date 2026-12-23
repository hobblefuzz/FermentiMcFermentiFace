"use strict";
// Writes the files of the logo from static/logo.js: node desktop/make_logo.js   (in dashboard/)
//
//   static/logo.svg        the flask alone (login, API page, menu)
//   static/logo_tile.svg   on its dark tile (favicon)
//   desktop/icon.png       1024 px, the tile on Apple's grid (824 px): PyInstaller makes the .icns / .ico from it
//   mcpb/icon.png          512 px, the tile (Claude Desktop extension, window of the desktop app)
//   static/icon-180.png    180 px, a full square (Home Screen of a phone; iOS rounds it)
//
// The PNGs need Google Chrome (CHROME = its path, if it is somewhere else).
const fs = require("fs"), os = require("os"), path = require("path"), { execFileSync } = require("child_process");
const { tokkuri, MARKC } = require("../static/logo.js");
const D = path.join(__dirname, ".."), CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const label = "FermentiMcFermentiFace", tile = opt => tokkuri({}, { tile: MARKC.tile, label, ...opt });

fs.writeFileSync(path.join(D, "static/logo.svg"), tokkuri({}, { label }) + "\n");
fs.writeFileSync(path.join(D, "static/logo_tile.svg"), tile() + "\n");

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "logo-"));
function png(file, size, art, pad = 0) {
  const html = path.join(tmp, "p.html");
  fs.writeFileSync(html, `<!doctype html><style>html,body{margin:0;background:transparent;overflow:hidden}svg{position:absolute;left:${pad}px;top:${pad}px;width:${size - 2 * pad}px;height:${size - 2 * pad}px}</style>${art}`);
  execFileSync(CHROME, ["--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1", `--user-data-dir=${path.join(tmp, "profile")}`,
    "--default-background-color=00000000", `--window-size=${size},${size}`, `--screenshot=${path.join(D, file)}`, "file://" + html], { stdio: "ignore" });
}
png("desktop/icon.png", 1024, tile(), 100);
png("mcpb/icon.png", 512, tile());
png("static/icon-180.png", 180, tile({ rx: 0 }));
fs.rmSync(tmp, { recursive: true, force: true });

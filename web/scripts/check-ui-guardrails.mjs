#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";

function printHelp() {
  console.log(`Usage: check-ui-guardrails.mjs [--root <dir>] [--help]

Enforces UI discipline on React + Tailwind v4 + shadcn/ui projects:
  1. Only src/theme.css may exist as a *.css file under src/.
  2. No raw color literals (#hex, rgb(), rgba(), hsl(), hsla()) in src/**/*.tsx (outside src/components/ui/).
  3. No inline style={{ ... }} in src/**/*.tsx (outside src/components/ui/) unless marked with /* dynamic-style */.
  4. No raw <dialog>, <select>, or type="checkbox" in business TSX files (use @/components/ui/*).
`);
}

function parseArgs(argv) {
  let root = process.cwd();
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--help" || arg === "-h") {
      printHelp();
      process.exit(0);
    }
    if (arg === "--root") {
      const next = argv[i + 1];
      if (!next) {
        console.error("Missing directory after --root");
        process.exit(2);
      }
      root = path.resolve(next);
      i += 1;
    } else {
      console.error(`Unknown argument: ${arg}`);
      process.exit(2);
    }
  }
  return { root };
}

function walkFiles(dir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...walkFiles(full));
    } else if (entry.isFile()) {
      out.push(full);
    }
  }
  return out;
}

function runChecks(root) {
  const srcDir = path.join(root, "src");
  if (!fs.existsSync(srcDir)) {
    console.error(`Source directory not found: ${srcDir}`);
    process.exit(2);
  }

  const files = walkFiles(srcDir);
  const violations = [];
  const uiPrefix = `src${path.sep}components${path.sep}ui${path.sep}`;

  for (const file of files) {
    const rel = path.relative(root, file);
    if (rel.endsWith(".css")) {
      if (rel !== `src${path.sep}theme.css`) {
        violations.push(`${rel}:1: only src/theme.css is allowed under src/ (found extra CSS file)`);
      }
      continue;
    }

    if (!rel.endsWith(".tsx")) continue;
    if (rel.startsWith(uiPrefix)) continue;

    const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);
    lines.forEach((line, idx) => {
      const lineNo = idx + 1;
      const trimmed = line.trim();
      if (trimmed.startsWith("//") || trimmed.startsWith("/*") || trimmed.startsWith("*")) {
        return;
      }

      if (/(?<!url\()#(?:[0-9a-fA-F]{3,8})\b|\brgba?\(|\bhsla?\(/.test(line)) {
        violations.push(`${rel}:${lineNo}: raw color literal forbidden outside src/theme.css`);
      }

      if (/\bstyle=\{\{/.test(line) && !line.includes("/* dynamic-style */")) {
        violations.push(`${rel}:${lineNo}: inline style={{...}} forbidden (use Tailwind utilities or /* dynamic-style */ for dynamic dimensions)`);
      }

      if (/<dialog\b/.test(line)) {
        violations.push(`${rel}:${lineNo}: raw <dialog> forbidden (use @/components/ui/dialog)`);
      }
      if (/<select\b/.test(line)) {
        violations.push(`${rel}:${lineNo}: raw <select> forbidden (use @/components/ui/select)`);
      }
      if (/type=["']checkbox["']/.test(line)) {
        violations.push(`${rel}:${lineNo}: raw type="checkbox" forbidden (use @/components/ui/checkbox)`);
      }
    });
  }

  if (violations.length > 0) {
    console.error(`UI guardrail check failed with ${violations.length} violation(s):`);
    for (const v of violations) {
      console.error(`  - ${v}`);
    }
    process.exit(1);
  }

  console.log(`UI guardrails OK (${files.length} files scanned under ${path.relative(process.cwd(), srcDir) || "src"})`);
}

const { root } = parseArgs(process.argv.slice(2));
runChecks(root);

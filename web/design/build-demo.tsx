// 生成 design/demo.html 和 design/demo.css。在 web/ 下运行：bun design/build-demo.tsx
import { renderToStaticMarkup } from "react-dom/server";
import { $ } from "bun";
import { Demo } from "./demo";

const dir = import.meta.dir;
const body = renderToStaticMarkup(<Demo />);
const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>中科大校内文库 · 目标设计演示</title>
<link rel="stylesheet" href="./demo.css">
</head>
<body>
${body}
</body>
</html>
`;
await Bun.write(`${dir}/demo.html`, html);
await $`bunx --bun @tailwindcss/cli@4.3.5 -i ${dir}/demo.input.css -o ${dir}/demo.css`.cwd(`${dir}/..`).quiet();
console.log("wrote design/demo.html and design/demo.css");

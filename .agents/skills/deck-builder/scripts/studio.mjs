#!/usr/bin/env node
/**
 * HTML Deck Builder Studio — Interactive Step-by-Step Web App Server
 *
 * Zero-dependency Node.js server wrapping:
 *   - build.mjs              (Markdown + YAML -> Interactive 16:9 HTML Deck)
 *   - extract-pptx-theme.py  (Corporate .pptx master -> Theme CSS + Spec + master.pptx)
 *   - export-pptx.py         (Markdown + YAML -> Editable native-chart .pptx)
 *   - patch-pptx.py          (Batch update existing .pptx + overlap & chart check)
 *
 * Usage:
 *   node .agents/skills/deck-builder/scripts/studio.mjs [--port 3001]
 */

import { createServer } from 'http';
import {
  readFileSync, writeFileSync, existsSync, statSync, readdirSync,
  mkdirSync, cpSync, unlinkSync
} from 'fs';
import { resolve, dirname, join, extname, basename } from 'path';
import { fileURLToPath } from 'url';
import { execFileSync } from 'child_process';

const __dirname = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(__dirname, '../../../..');
const STUDIO_UI = resolve(REPO_ROOT, 'studio/index.html');
const BUILD_SCRIPT = resolve(__dirname, 'build.mjs');
const EXTRACT_PPTX_SCRIPT = resolve(__dirname, 'extract-pptx-theme.py');
const EXPORT_PPTX_SCRIPT = resolve(__dirname, 'export-pptx.py');
const PATCH_PPTX_SCRIPT = resolve(__dirname, 'patch-pptx.py');

const args = process.argv.slice(2);
let port = 3001;
const portIdx = args.indexOf('--port');
if (portIdx !== -1 && args[portIdx + 1]) {
  port = parseInt(args[portIdx + 1], 10) || 3001;
}

const RESERVED_DIRS = new Set(['.git', '.agents', 'config', 'studio', 'node_modules', 'dist', 'build']);
const BUILTIN_THEMES = [
  { id: 'modern-magazine', name: 'Modern Magazine', bg: '#ffffff', text: '#111111', accent: '#e10600', desc: '現代雜誌黑白紅（預設）' },
  { id: 'dark-cyberpunk', name: 'Dark Cyberpunk', bg: '#0c0d14', text: '#f0f2f5', accent: '#00f0ff', desc: '深色賽博龐克霓虹青' },
  { id: 'nordic-frost', name: 'Nordic Frost', bg: '#f4f7f6', text: '#1d2d44', accent: '#3a86c8', desc: '北歐冰霜藍灰極簡' },
  { id: 'forest-retreat', name: 'Forest Retreat', bg: '#fafaf7', text: '#1b2e26', accent: '#2d6a4f', desc: '自然森林永續深綠' },
  { id: 'warm-terracotta', name: 'Warm Terracotta', bg: '#faf6f0', text: '#2b1a13', accent: '#c97a53', desc: '溫潤陶土人文米色' },
  { id: 'royal-navy', name: 'Royal Navy', bg: '#0f1a2c', text: '#e5e9f0', accent: '#d4af37', desc: '尊榮深藍奢華金' },
  { id: 'sakura-blossom', name: 'Sakura Blossom', bg: '#fffbfb', text: '#331d23', accent: '#ff758c', desc: '柔和櫻花活潑粉' },
  { id: 'monochrome-sleek', name: 'Monochrome Sleek', bg: '#121212', text: '#f8f9fa', accent: '#ffffff', desc: '極簡工業純黑灰白' },
  { id: 'sunset-glow', name: 'Sunset Glow', bg: '#fff9f2', text: '#22252a', accent: '#f77f00', desc: '暖陽橘紅活力配色' },
  { id: 'academic-editorial', name: 'Academic Editorial', bg: '#fdfbf7', text: '#2a2a2a', accent: '#8b0000', desc: '學術襯線典雅酒紅' },
];

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.svg': 'image/svg+xml',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.mp4': 'video/mp4',
  '.pdf': 'application/pdf',
  '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
};

function isValidCourseName(name) {
  return typeof name === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(name) && !RESERVED_DIRS.has(name);
}

function isValidOutputFile(name, allowedExts) {
  if (typeof name !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}$/.test(name)) return false;
  const ext = extname(name).toLowerCase();
  return allowedExts.includes(ext);
}

function resolveCourseDir(name) {
  if (!isValidCourseName(name)) throw new Error('課程名稱僅允許英數字、底線與連字號');
  return resolve(REPO_ROOT, name);
}

function findPythonCommand() {
  for (const cmd of ['python', 'python3', 'py']) {
    try {
      execFileSync(cmd, ['-c', 'import pptx'], { stdio: 'pipe', timeout: 5000 });
      return cmd;
    } catch {
      // try next
    }
  }
  return null;
}

const PYTHON_CMD = findPythonCommand();

function runCmd(cmd, cmdArgs) {
  try {
    const stdout = execFileSync(cmd, cmdArgs, {
      cwd: REPO_ROOT,
      encoding: 'utf-8',
      stdio: ['ignore', 'pipe', 'pipe'],
      maxBuffer: 10 * 1024 * 1024,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    });
    return { ok: true, output: stdout.trim() };
  } catch (err) {
    const out = [err.stdout, err.stderr, err.message].filter(Boolean).join('\n').trim();
    return { ok: false, status: err.status || 1, output: out };
  }
}

function listCourses() {
  const entries = readdirSync(REPO_ROOT, { withFileTypes: true });
  const courses = [];
  for (const ent of entries) {
    if (!ent.isDirectory() || ent.name.startsWith('.') || RESERVED_DIRS.has(ent.name)) continue;
    const dir = join(REPO_ROOT, ent.name);
    if (existsSync(join(dir, 'content.md')) || existsSync(join(dir, 'config/global.yaml'))) {
      courses.push({
        name: ent.name,
        hasHtml: existsSync(join(dir, 'index.html')),
        hasPptx: existsSync(join(dir, 'deck.pptx')),
        hasMaster: existsSync(join(dir, 'config/master.pptx')),
      });
    }
  }
  return courses.sort((a, b) => a.name.localeCompare(b.name));
}

function getCourseDetails(name) {
  const dir = resolveCourseDir(name);
  if (!existsSync(dir)) throw new Error(`找不到課程資料夾：${name}`);

  const readOpt = (rel) => {
    const p = join(dir, rel);
    return existsSync(p) ? readFileSync(p, 'utf-8') : '';
  };

  const slidesDir = join(dir, 'slides');
  const customSlides = existsSync(slidesDir)
    ? readdirSync(slidesDir).filter(f => f.endsWith('.html')).sort()
    : [];

  const outputs = readdirSync(dir)
    .filter(f => /\.(html|pptx)$/i.test(f))
    .map(f => {
      const st = statSync(join(dir, f));
      return { name: f, ext: extname(f).toLowerCase(), size: st.size, mtime: st.mtime.toISOString() };
    })
    .sort((a, b) => b.mtime.localeCompare(a.mtime));

  let masterSpec = null;
  const specPath = join(dir, 'config/pptx-master-spec.json');
  if (existsSync(specPath)) {
    try {
      masterSpec = JSON.parse(readFileSync(specPath, 'utf-8'));
    } catch { /* ignore */ }
  }

  return {
    name,
    globalYaml: readOpt('config/global.yaml'),
    configYaml: readOpt('config.yaml'),
    contentMd: readOpt('content.md'),
    hasMaster: existsSync(join(dir, 'config/master.pptx')),
    hasCustomCss: existsSync(join(dir, 'config/custom-theme.css')),
    masterSpec,
    masterSkillMd: readOpt('config/pptx-master-skill.md'),
    customSlides,
    outputs,
  };
}

function createCourse(name, title) {
  const dir = resolveCourseDir(name);
  if (existsSync(dir)) throw new Error(`課程資料夾「${name}」已存在`);

  mkdirSync(join(dir, 'config'), { recursive: true });
  mkdirSync(join(dir, 'assets'), { recursive: true });
  mkdirSync(join(dir, 'slides'), { recursive: true });

  const rootConfig = join(REPO_ROOT, 'config');
  if (existsSync(rootConfig)) {
    cpSync(rootConfig, join(dir, 'config'), { recursive: true });
  } else {
    writeFileSync(join(dir, 'config/global.yaml'), 'page:\n  lang: zh-TW\n  theme: modern-magazine\ninstructor:\n  name: "講師姓名"\n  tagline: "職稱 / 單位"\n  bio: "請於此填寫講師簡介"\nfooter:\n  cta: "感謝聆聽"\n  copyright: "© 2026"\n', 'utf-8');
  }

  const safeTitle = (title || name).replace(/"/g, '\\"');
  const starterConfig = `page:
  lang: zh-TW
  theme: modern-magazine
  body_font_scale: 0
  title: "${safeTitle}"
  badge: "HTML DECK · 簡報專案"
  hero_title: "${safeTitle}"
  subtitle: "透過 HTML-Deck-builder 產出的互動式 16:9 簡報與可編輯 PPTX"

quotes:
  opening:
    text: "一頁只講一個重點：數據用互動圖表，觀念用震撼數字與簡潔句。"

footer:
  slide_text: "${safeTitle}｜公開資訊"
  cta: "感謝聆聽，歡迎交流指教"
  copyright: "© 2026"
  show_socials: true
`;
  const starterContent = `# 1. 關鍵成果與核心觀點
> 每頁聚焦一個核心訊息，兼顧互動體驗與可維護性。

### 📊 核心成果大數字
[metric value="12860" target="10000" unit="台" delta="+28.6%" label="年度關鍵指標" sub="超過原定目標 28.6%，切入頁面自動執行動態計數"]
[source text="來源：年度報告 p.05"]

### 🟧 年度趨勢柱狀圖（重點標示 2025）
[chart type="column" title="歷年實績與目標比較" unit="%" target="100" highlight="2025" highlight_color="#F38200"]
- 2023 實績 | 86.0 | 基礎建置階段
- 2024 實績 | 94.5 | 流程優化提升效率
- 2025 實績 | 112.4 | 突破目標，以品牌橙色高亮標示
- 2026 目標 | 120.0 | 擴大導入與自動化
[/chart]
[source text="來源：2025 報告精華版 p.18"]

---

# 2. 執行流程與互動驗證
> 支援路徑篩選、逐步播放與隨堂測驗。

### 🚀 標準執行步驟
[flow]
1. [一般流程] 整理大綱 — 使用 NotebookLM 拆分逐頁重點 | 確認關鍵數據與原文出處頁次。
2. [一般流程] 編輯內容 — 套用互動元件短代碼 | 以 Markdown 維護並支援即時熱重載預覽。
3. [雙軌輸出] 產出簡報 — 同時產出 HTML 與可編輯 PPTX | 現場演示用 HTML，公文歸檔用原生圖表 PPTX。
[/flow]

---

# 總結

[summary]
- 📐 **1920×1080 等比縮放** | 任何螢幕比例皆不跑版、不裁切
- 📊 **原生雙軌輸出** | 一份講稿同步產出互動網頁與可編輯 PPTX
- 🎨 **品牌一致性** | 支援 10 套主題與公司 PPTX 母版擷取
[/summary]
`;

  writeFileSync(join(dir, 'config.yaml'), starterConfig, 'utf-8');
  writeFileSync(join(dir, 'content.md'), starterContent, 'utf-8');
  return getCourseDetails(name);
}

function readRequestBody(req, maxBytes = 50 * 1024 * 1024) {
  return new Promise((resolveBody, rejectBody) => {
    const chunks = [];
    let total = 0;
    req.on('data', chunk => {
      total += chunk.length;
      if (total > maxBytes) {
        rejectBody(new Error('上傳檔案超過 50MB 限制'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => resolveBody(Buffer.concat(chunks)));
    req.on('error', rejectBody);
  });
}

function sendJson(res, status, data) {
  const payload = JSON.stringify(data);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  res.end(payload);
}

const server = createServer(async (req, res) => {
  try {
    const parsed = new URL(req.url, `http://localhost:${port}`);
    const pathname = parsed.pathname;

    // ─── Studio UI ───
    if (req.method === 'GET' && (pathname === '/' || pathname === '/index.html')) {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
      res.end(readFileSync(STUDIO_UI, 'utf-8'));
      return;
    }

    // ─── Live preview of compiled course files ───
    if (req.method === 'GET' && pathname.startsWith('/preview/')) {
      const rest = pathname.slice('/preview/'.length);
      const slashIdx = rest.indexOf('/');
      const courseName = slashIdx === -1 ? rest : rest.slice(0, slashIdx);
      const relFile = slashIdx === -1 ? 'index.html' : (rest.slice(slashIdx + 1) || 'index.html');
      const courseDir = resolveCourseDir(courseName);
      let filePath = resolve(courseDir, decodeURIComponent(relFile));
      if (!filePath.startsWith(courseDir)) {
        res.writeHead(403);
        res.end('Forbidden');
        return;
      }
      if (!existsSync(filePath)) {
        const fallback = resolve(REPO_ROOT, decodeURIComponent(relFile));
        if (fallback.startsWith(REPO_ROOT) && existsSync(fallback)) filePath = fallback;
      }
      if (existsSync(filePath) && statSync(filePath).isFile()) {
        const ext = extname(filePath).toLowerCase();
        res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream', 'Cache-Control': 'no-store' });
        res.end(readFileSync(filePath));
      } else {
        res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
        res.end('Preview file not found. Please build HTML first.');
      }
      return;
    }

    // ─── Download generated artifact ───
    if (req.method === 'GET' && pathname === '/api/download') {
      const courseName = parsed.searchParams.get('course') || '';
      const fileName = parsed.searchParams.get('file') || '';
      const courseDir = resolveCourseDir(courseName);
      if (!isValidOutputFile(fileName, ['.html', '.pptx', '.md', '.yaml', '.css', '.json'])) {
        sendJson(res, 400, { error: '無效的檔案名稱' });
        return;
      }
      const target = resolve(courseDir, fileName);
      if (!target.startsWith(courseDir) || !existsSync(target)) {
        sendJson(res, 404, { error: '檔案不存在' });
        return;
      }
      const ext = extname(target).toLowerCase();
      res.writeHead(200, {
        'Content-Type': MIME[ext] || 'application/octet-stream',
        'Content-Disposition': `attachment; filename*=UTF-8''${encodeURIComponent(basename(target))}`,
      });
      res.end(readFileSync(target));
      return;
    }

    // ─── API: List courses & capabilities ───
    if (req.method === 'GET' && pathname === '/api/courses') {
      sendJson(res, 200, {
        courses: listCourses(),
        themes: BUILTIN_THEMES,
        pptxEnabled: Boolean(PYTHON_CMD),
      });
      return;
    }

    // ─── API: Create new course ───
    if (req.method === 'POST' && pathname === '/api/courses') {
      const body = JSON.parse((await readRequestBody(req)).toString('utf-8') || '{}');
      const details = createCourse(body.name, body.title);
      sendJson(res, 200, { ok: true, course: details, courses: listCourses() });
      return;
    }

    // ─── API: Get course details ───
    if (req.method === 'GET' && pathname === '/api/course') {
      const name = parsed.searchParams.get('name') || '';
      sendJson(res, 200, getCourseDetails(name));
      return;
    }

    // ─── API: Save course files ───
    if (req.method === 'POST' && pathname === '/api/course/save') {
      const body = JSON.parse((await readRequestBody(req)).toString('utf-8') || '{}');
      const dir = resolveCourseDir(body.name);
      if (!existsSync(dir)) throw new Error(`課程資料夾不存在：${body.name}`);
      if (typeof body.globalYaml === 'string') {
        mkdirSync(join(dir, 'config'), { recursive: true });
        writeFileSync(join(dir, 'config/global.yaml'), body.globalYaml, 'utf-8');
      }
      if (typeof body.configYaml === 'string') {
        writeFileSync(join(dir, 'config.yaml'), body.configYaml, 'utf-8');
      }
      if (typeof body.contentMd === 'string') {
        writeFileSync(join(dir, 'content.md'), body.contentMd, 'utf-8');
      }
      sendJson(res, 200, { ok: true, course: getCourseDetails(body.name) });
      return;
    }

    // ─── API: Save custom HTML slide ───
    if (req.method === 'POST' && pathname === '/api/custom-slide/save') {
      const body = JSON.parse((await readRequestBody(req)).toString('utf-8') || '{}');
      const dir = resolveCourseDir(body.course);
      const filename = body.filename || 'custom-01.html';
      if (!isValidOutputFile(filename, ['.html'])) {
        sendJson(res, 400, { error: '檔名需為英數字且以 .html 結尾（例如 gantt.html）' });
        return;
      }
      mkdirSync(join(dir, 'slides'), { recursive: true });
      writeFileSync(join(dir, 'slides', filename), String(body.html || ''), 'utf-8');
      sendJson(res, 200, {
        ok: true,
        shortcode: `[custom-slide src="slides/${filename}" title="${String(body.title || filename).replace(/"/g, '')}"]`,
        course: getCourseDetails(body.course),
      });
      return;
    }

    // ─── API: Build interactive HTML deck ───
    if (req.method === 'POST' && pathname === '/api/build/html') {
      const body = JSON.parse((await readRequestBody(req)).toString('utf-8') || '{}');
      const dir = resolveCourseDir(body.course);
      const outFile = body.outFile ? body.outFile.trim() : 'index.html';
      if (!isValidOutputFile(outFile, ['.html'])) {
        sendJson(res, 400, { error: '輸出 HTML 檔名格式不正確（需以 .html 結尾）' });
        return;
      }
      const cmdArgs = [BUILD_SCRIPT, dir, '--out', outFile];
      if (body.check) cmdArgs.push('--check');
      const result = runCmd(process.execPath, cmdArgs);
      sendJson(res, result.ok || result.status === 2 ? 200 : 500, {
        ok: result.ok,
        hasWarnings: result.status === 2,
        output: result.output,
        previewUrl: `/preview/${encodeURIComponent(body.course)}/${encodeURIComponent(outFile)}?t=${Date.now()}`,
        downloadUrl: `/api/download?course=${encodeURIComponent(body.course)}&file=${encodeURIComponent(outFile)}`,
        course: getCourseDetails(body.course),
      });
      return;
    }

    // ─── API: Extract corporate PPTX master ───
    if (req.method === 'POST' && pathname === '/api/pptx/extract') {
      if (!PYTHON_CMD) {
        sendJson(res, 400, { error: '本機尚未安裝 python-pptx，請先執行 pip install -r requirements-pptx.txt' });
        return;
      }
      const courseName = parsed.searchParams.get('course') || '';
      const themeName = (parsed.searchParams.get('themeName') || 'corporate-master').replace(/[^a-zA-Z0-9_-]/g, '') || 'corporate-master';
      const dir = resolveCourseDir(courseName);
      const buf = await readRequestBody(req);
      if (!buf.length) {
        sendJson(res, 400, { error: '未收到 .pptx 檔案資料' });
        return;
      }
      mkdirSync(join(dir, 'config'), { recursive: true });
      const uploadedPath = join(dir, 'config', '_uploaded-master.pptx');
      writeFileSync(uploadedPath, buf);
      const result = runCmd(PYTHON_CMD, [EXTRACT_PPTX_SCRIPT, uploadedPath, '--out', dir, '--theme-name', themeName]);
      try { unlinkSync(uploadedPath); } catch { /* ignore */ }
      sendJson(res, result.ok ? 200 : 500, {
        ok: result.ok,
        themeName,
        output: result.output,
        course: getCourseDetails(courseName),
      });
      return;
    }

    // ─── API: Export editable native-chart PPTX ───
    if (req.method === 'POST' && pathname === '/api/build/pptx') {
      if (!PYTHON_CMD) {
        sendJson(res, 400, { error: '本機尚未安裝 python-pptx，請先執行 pip install -r requirements-pptx.txt' });
        return;
      }
      const body = JSON.parse((await readRequestBody(req)).toString('utf-8') || '{}');
      const dir = resolveCourseDir(body.course);
      const outFile = body.outFile ? body.outFile.trim() : 'deck.pptx';
      if (!isValidOutputFile(outFile, ['.pptx'])) {
        sendJson(res, 400, { error: '輸出 PPTX 檔名格式不正確（需以 .pptx 結尾）' });
        return;
      }
      const cmdArgs = [EXPORT_PPTX_SCRIPT, dir, '--out', join(dir, outFile)];
      if (body.useMaster === false) {
        // Explicit skip if user wants built-in theme instead of config/master.pptx
        cmdArgs.push('--template', join(dir, '__nonexistent_skip_master__.pptx'));
      }
      const result = runCmd(PYTHON_CMD, cmdArgs);
      sendJson(res, result.ok ? 200 : 500, {
        ok: result.ok,
        output: result.output,
        fileName: outFile,
        downloadUrl: `/api/download?course=${encodeURIComponent(body.course)}&file=${encodeURIComponent(outFile)}`,
        course: getCourseDetails(body.course),
      });
      return;
    }

    // ─── API: Batch patch PPTX (existing course file or uploaded base64) ───
    if (req.method === 'POST' && pathname === '/api/patch/pptx') {
      if (!PYTHON_CMD) {
        sendJson(res, 400, { error: '本機尚未安裝 python-pptx，請先執行 pip install -r requirements-pptx.txt' });
        return;
      }
      const body = JSON.parse((await readRequestBody(req)).toString('utf-8') || '{}');
      const dir = resolveCourseDir(body.course);
      const outFile = body.outFile ? body.outFile.trim() : 'deck-v2.pptx';
      if (!isValidOutputFile(outFile, ['.pptx'])) {
        sendJson(res, 400, { error: '另存檔名需以 .pptx 結尾（例如 deck-v2.pptx）' });
        return;
      }

      let srcPath = '';
      let tempUpload = false;
      if (body.uploadBase64) {
        srcPath = join(dir, '_temp-patch-input.pptx');
        writeFileSync(srcPath, Buffer.from(body.uploadBase64, 'base64'));
        tempUpload = true;
      } else {
        const srcFile = body.sourceFile || 'deck.pptx';
        if (!isValidOutputFile(srcFile, ['.pptx'])) {
          sendJson(res, 400, { error: '來源 PPTX 檔名無效' });
          return;
        }
        srcPath = join(dir, srcFile);
        if (!existsSync(srcPath)) {
          sendJson(res, 404, { error: `找不到來源檔案 ${srcFile}，請先於步驟 4 匯出或直接上傳 .pptx` });
          return;
        }
      }

      const cmdArgs = [PATCH_PPTX_SCRIPT, srcPath, '--out', join(dir, outFile)];
      const bodyStep = parseInt(body.bodyStep ?? '0', 10);
      if (Number.isFinite(bodyStep) && bodyStep !== 0) {
        cmdArgs.push('--body-step', String(bodyStep));
      }
      if (body.allBody) cmdArgs.push('--all-body');
      if (body.footer) cmdArgs.push('--footer', String(body.footer));
      if (body.keepPageNumber !== false) cmdArgs.push('--keep-page-number');
      if (body.includeFirst) cmdArgs.push('--include-first');
      if (body.skipLast) cmdArgs.push('--skip-last');
      if (Array.isArray(body.chartHighlights)) {
        for (const h of body.chartHighlights) {
          if (h && h.keyword && h.color) {
            cmdArgs.push('--chart-highlight', `${h.keyword}:${h.color}`);
          }
        }
      }
      if (body.checkOverlap !== false) cmdArgs.push('--check-overlap');

      const result = runCmd(PYTHON_CMD, cmdArgs);
      if (tempUpload) {
        try { unlinkSync(srcPath); } catch { /* ignore */ }
      }

      sendJson(res, result.ok ? 200 : (result.status === 2 ? 200 : 500), {
        ok: result.ok,
        hasOverlapIssue: result.status === 2,
        output: result.output,
        fileName: outFile,
        downloadUrl: `/api/download?course=${encodeURIComponent(body.course)}&file=${encodeURIComponent(outFile)}`,
        course: getCourseDetails(body.course),
      });
      return;
    }

    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('404 Not Found');
  } catch (err) {
    sendJson(res, 500, { error: err.message || String(err) });
  }
});

server.listen(port, () => {
  console.log(`\n✨ HTML Deck Builder Studio running at: http://localhost:${port}`);
  console.log(`   Workspace   : ${REPO_ROOT}`);
  console.log(`   PPTX Engine : ${PYTHON_CMD ? `Ready (${PYTHON_CMD} + python-pptx)` : 'Disabled (install python-pptx to enable)'}`);
});

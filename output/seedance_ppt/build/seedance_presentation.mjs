// Node-oriented editable pro deck builder.
// Run this after editing SLIDES, SOURCES, and layout functions.
// The init script installs a sibling node_modules/@oai/artifact-tool package link
// and package.json with type=module for shell-run eval builders. Run with the
// Node executable from Codex workspace dependencies or the platform-appropriate
// command emitted by the init script.
// Do not use pnpm exec from the repo root or any Node binary whose module
// lookup cannot resolve the builder's sibling node_modules/@oai/artifact-tool.

const fs = await import("node:fs/promises");
const path = await import("node:path");
const { Presentation, PresentationFile } = await import("@oai/artifact-tool");

const W = 1280;
const H = 720;

const DECK_ID = "seedance-2-presentation";
const OUT_DIR = "/Users/xcz/Documents/xiangtie_ocr_clean/output/seedance_ppt";
const REF_DIR = "/Users/xcz/Documents/xiangtie_ocr_clean/output/seedance_ppt/ref";
const SCRATCH_DIR = path.resolve(process.env.PPTX_SCRATCH_DIR || path.join("tmp", "slides", DECK_ID));
const PREVIEW_DIR = path.join(SCRATCH_DIR, "preview");
const VERIFICATION_DIR = path.join(SCRATCH_DIR, "verification");
const INSPECT_PATH = path.join(SCRATCH_DIR, "inspect.ndjson");
const MAX_RENDER_VERIFY_LOOPS = 3;

const INK = "#101214";
const GRAPHITE = "#30363A";
const MUTED = "#687076";
const PAPER = "#F7F4ED";
const PAPER_96 = "#F7F4EDF5";
const WHITE = "#FFFFFF";
const ACCENT = "#27C47D";
const ACCENT_DARK = "#116B49";
const GOLD = "#D7A83D";
const CORAL = "#E86F5B";
const TRANSPARENT = "#00000000";

const TITLE_FACE = "Caladea";
const BODY_FACE = "Lato";
const MONO_FACE = "Aptos Mono";

const FALLBACK_PLATE_DATA_URL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=";

const SOURCES = {
  primary: "Team Seedance et al. Seedance 2.0: Advancing Video Generation for World Complexity. arXiv:2604.14148, submitted Apr 15, 2026.",
  platform: "Official product page cited by the paper: https://seed.bytedance.com/seedance2_0",
};

const SLIDES = [
  {
    "kicker": "PAPER READING",
    "title": "Seedance 2.0\nAdvancing Video Generation for World Complexity",
    "subtitle": "一篇面向产品化视频生成的系统论文：强调真实世界复杂度、多模态控制与原生音视频联合生成。",
    "expectedVisual": "Title slide built around the paper cover.",
    "moment": "核心判断：这更像一篇系统能力报告，而不是方法细节完全公开的研究论文。",
    "notes": "开场先交代论文定位。它报告的是 ByteDance Seed 团队在 2026 年发布的多模态音视频生成系统，亮点在能力整合和评测结果，而不是完整训练 recipe。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "AT A GLANCE",
    "title": "论文到底在讲什么",
    "subtitle": "一句话概括：Seedance 2.0 试图把文本、图像、音频、视频四类条件统一到一个原生音视频生成框架里。",
    "expectedVisual": "Three framing cards.",
    "cards": [
      [
        "定位",
        "面向大规模创作平台的原生 audio-video 生成模型，目标是提升质量、可控性与生产可用度。"
      ],
      [
        "输入输出",
        "支持 text, image, audio, video 四种输入模态，直接生成 4 到 15 秒、480p/720p 的音视频结果。"
      ],
      [
        "任务范围",
        "覆盖 text-to-video, image-to-video, reference-to-video、视频编辑、视频续写与多模态参考生成。"
      ]
    ],
    "notes": "这一页用来帮听众快速建立心智模型：它不是单一 T2V 模型，而是带有编辑和参考能力的统一创作引擎。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "CLAIMS",
    "title": "作者最想强调的三件事",
    "subtitle": "论文的贡献点主要不是新损失函数，而是“复杂世界建模 + 多模态可控 + 音视频一体化”的系统升级。",
    "expectedVisual": "Three large metric-style claim cards.",
    "metrics": [
      [
        "4 模态",
        "统一输入接口",
        "Text / Image / Audio / Video"
      ],
      [
        "15 秒",
        "原生生成时长",
        "支持 4 到 15 秒音视频直接生成"
      ],
      [
        "720p",
        "原生输出分辨率",
        "公开平台当前提供 480p 与 720p"
      ]
    ],
    "notes": "这里把论文 claims 收束成三项最容易复述的要点。后面几页再用评测结果去支撑这些 claim 是否成立。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "CAPABILITIES",
    "title": "能力版图比传统 T2V 更宽",
    "subtitle": "Seedance 2.0 强调的是“参考 + 编辑 + 连续镜头 + 音画同步”的组合式创作能力。",
    "expectedVisual": "Three capability cards.",
    "cards": [
      [
        "参考生成",
        "可组合使用图像、视频、音频等参考信号，约束构图、镜头语言、动作节奏和声音特征。"
      ],
      [
        "编辑与续写",
        "支持对指定片段、角色、动作或情节进行定向修改，也支持延续已有镜头生成后续内容。"
      ],
      [
        "导演能力",
        "作者声称模型具备基础 shot planning 与 cinematographic reasoning，能处理多镜头、多角度和叙事节奏。"
      ]
    ],
    "notes": "这页适合讲为什么它更像内容生产工具而不是单纯 demo 模型。重点是多模态参考和编辑闭环。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "EVALUATION",
    "title": "评测设计覆盖三类主任务",
    "subtitle": "作者与媒体行业专家共同建立 benchmark，核心考察视频质量、音频质量、指令跟随与参考一致性。",
    "expectedVisual": "Three evaluation cards.",
    "cards": [
      [
        "T2V",
        "Text-to-Video 对比 Sora 2 Pro、Veo 3.1、Kling 3.0 等商业模型，关注运动、美学与音画同步。"
      ],
      [
        "I2V",
        "Image-to-Video 更强调图像保持、复杂运动稳定性、镜头语言表达以及音频跟随能力。"
      ],
      [
        "R2V / 编辑",
        "Reference-to-Video 与编辑任务重点看 multi-modal task following、editing consistency 和 reference alignment。"
      ]
    ],
    "notes": "可以提醒听众：这是强产品视角 benchmark，维度很全面，但仍然主要来自作者主导的评测体系。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "RESULTS",
    "title": "Text-to-Video 上的核心结果",
    "subtitle": "论文最强的证据是：在自建 SeedVideoBench 2.0 与偏好测试里，Seedance 2.0 在多个维度都排在第一。",
    "expectedVisual": "Three metric cards with key numbers.",
    "metrics": [
      [
        "3.75",
        "Motion Quality",
        "Table 1；比第二名至少高 0.65"
      ],
      [
        "+0.86",
        "相对 Seedance 1.5 平均提升",
        "六个 T2V 维度平均增幅"
      ],
      [
        "26.92%",
        "偏好胜率提升最大项",
        "Audio Prompt Following 用户偏好提升"
      ]
    ],
    "notes": "这里的数字直接来自论文表格与偏好结果。你可以顺带指出：作者特别强调 motion quality、AV sync 与 audio prompt following 的优势。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "STRENGTHS",
    "title": "从结果里能读出的真实优势",
    "subtitle": "如果把宣传语降噪，这篇论文最可信的亮点主要落在运动、镜头语言、多模态参考和音画协同。",
    "expectedVisual": "Three strengths cards.",
    "cards": [
      [
        "复杂运动",
        "论文多次强调 sports、combat、micro-expression 等高动态场景，认为其物理合理性和时序稳定性明显提升。"
      ],
      [
        "镜头与叙事",
        "不仅追求单帧漂亮，还强调多镜头、多角度、镜头调度和 narrative pacing，这更贴近真实视频生产。"
      ],
      [
        "音视频一体",
        "论文把 binaural audio、dialogue、ambient sound 与视觉动作同步作为差异化卖点，而不是把音频视作外挂模块。"
      ]
    ],
    "notes": "这一页建议用“最可信优势”来讲，而不是照搬作者所有宣传语。这样汇报会更有判断力。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "CRITICAL READ",
    "title": "这篇论文也有明显局限",
    "subtitle": "它很适合展示产品能力，但对研究复现与机制解释仍然不够透明，因此阅读时要分清“结果”与“原理”。",
    "expectedVisual": "Three critique cards.",
    "cards": [
      [
        "方法细节有限",
        "虽然反复提到 unified architecture，但训练数据、模型规模、核心模块设计与消融实验公开得并不充分。"
      ],
      [
        "评测主导权在作者",
        "benchmark 与 public user test 都由作者主导，维度很全，但仍可能天然偏向产品目标与内部 prompt 设计。"
      ],
      [
        "剩余问题仍存在",
        "论文自己也承认 multi-subject consistency、text restoration accuracy 与复杂编辑任务还有优化空间。"
      ]
    ],
    "notes": "把这页讲出来会让整场汇报更平衡。结论可以是：结果很强，但它更像工业系统报告，不是完整开放的学术方法论文。",
    "sources": [
      "primary"
    ]
  },
  {
    "kicker": "TAKEAWAYS",
    "title": "汇报收束：我们应该记住什么",
    "subtitle": "如果只保留三句结论，这页就是最后落点，也适合用来引出讨论和问答。",
    "expectedVisual": "Three takeaway metric cards.",
    "metrics": [
      [
        "系统化",
        "从单点生成走向创作工作流",
        "统一参考、编辑、续写与原生音视频"
      ],
      [
        "产品化",
        "价值体现在可用度而不只是 demo",
        "广告、影视、游戏、解说等场景"
      ],
      [
        "未完全开放",
        "结果强于原理公开程度",
        "读者更容易验证效果，较难复现方法"
      ]
    ],
    "notes": "结尾建议回到一个判断：Seedance 2.0 展示了工业视频生成的下一阶段方向，但学术层面的开放性和可复现性仍有距离。",
    "sources": [
      "primary",
      "platform"
    ]
  }
];

const inspectRecords = [];

async function pathExists(filePath) {
  try {
    await fs.access(filePath);
    return true;
  } catch {
    return false;
  }
}

async function readImageBlob(imagePath) {
  const bytes = await fs.readFile(imagePath);
  if (!bytes.byteLength) {
    throw new Error(`Image file is empty: ${imagePath}`);
  }
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
}

async function normalizeImageConfig(config) {
  if (!config.path) {
    return config;
  }
  const { path: imagePath, ...rest } = config;
  return {
    ...rest,
    blob: await readImageBlob(imagePath),
  };
}

async function ensureDirs() {
  await fs.mkdir(OUT_DIR, { recursive: true });
  const obsoleteFinalArtifacts = [
    "preview",
    "verification",
    "inspect.ndjson",
    ["presentation", "proto.json"].join("_"),
    ["quality", "report.json"].join("_"),
  ];
  for (const obsolete of obsoleteFinalArtifacts) {
    await fs.rm(path.join(OUT_DIR, obsolete), { recursive: true, force: true });
  }
  await fs.mkdir(SCRATCH_DIR, { recursive: true });
  await fs.mkdir(PREVIEW_DIR, { recursive: true });
  await fs.mkdir(VERIFICATION_DIR, { recursive: true });
}

function lineConfig(fill = TRANSPARENT, width = 0) {
  return { style: "solid", fill, width };
}

function recordShape(slideNo, shape, role, shapeType, x, y, w, h) {
  if (!slideNo) return;
  inspectRecords.push({
    kind: "shape",
    slide: slideNo,
    id: shape?.id || `slide-${slideNo}-${role}-${inspectRecords.length + 1}`,
    role,
    shapeType,
    bbox: [x, y, w, h],
  });
}

function addShape(slide, geometry, x, y, w, h, fill = TRANSPARENT, line = TRANSPARENT, lineWidth = 0, meta = {}) {
  const shape = slide.shapes.add({
    geometry,
    position: { left: x, top: y, width: w, height: h },
    fill,
    line: lineConfig(line, lineWidth),
  });
  recordShape(meta.slideNo, shape, meta.role || geometry, geometry, x, y, w, h);
  return shape;
}

function normalizeText(text) {
  if (Array.isArray(text)) {
    return text.map((item) => String(item ?? "")).join("\n");
  }
  return String(text ?? "");
}

function textLineCount(text) {
  const value = normalizeText(text);
  if (!value.trim()) {
    return 0;
  }
  return Math.max(1, value.split(/\n/).length);
}

function requiredTextHeight(text, fontSize, lineHeight = 1.18, minHeight = 8) {
  const lines = textLineCount(text);
  if (lines === 0) {
    return minHeight;
  }
  return Math.max(minHeight, lines * fontSize * lineHeight);
}

function assertTextFits(text, boxHeight, fontSize, role = "text") {
  const required = requiredTextHeight(text, fontSize);
  const tolerance = Math.max(2, fontSize * 0.08);
  if (normalizeText(text).trim() && boxHeight + tolerance < required) {
    throw new Error(
      `${role} text box is too short: height=${boxHeight.toFixed(1)}, required>=${required.toFixed(1)}, ` +
        `lines=${textLineCount(text)}, fontSize=${fontSize}, text=${JSON.stringify(normalizeText(text).slice(0, 90))}`,
    );
  }
}

function wrapText(text, widthChars) {
  const words = normalizeText(text).split(/\s+/).filter(Boolean);
  const lines = [];
  let current = "";
  for (const word of words) {
    const next = current ? `${current} ${word}` : word;
    if (next.length > widthChars && current) {
      lines.push(current);
      current = word;
    } else {
      current = next;
    }
  }
  if (current) {
    lines.push(current);
  }
  return lines.join("\n");
}

function recordText(slideNo, shape, role, text, x, y, w, h) {
  const value = normalizeText(text);
  inspectRecords.push({
    kind: "textbox",
    slide: slideNo,
    id: shape?.id || `slide-${slideNo}-${role}-${inspectRecords.length + 1}`,
    role,
    text: value,
    textPreview: value.replace(/\n/g, " | ").slice(0, 180),
    textChars: value.length,
    textLines: textLineCount(value),
    bbox: [x, y, w, h],
  });
}

function recordImage(slideNo, image, role, imagePath, x, y, w, h) {
  inspectRecords.push({
    kind: "image",
    slide: slideNo,
    id: image?.id || `slide-${slideNo}-${role}-${inspectRecords.length + 1}`,
    role,
    path: imagePath,
    bbox: [x, y, w, h],
  });
}

function applyTextStyle(box, text, size, color, bold, face, align, valign, autoFit, listStyle) {
  box.text = text;
  box.text.fontSize = size;
  box.text.color = color;
  box.text.bold = Boolean(bold);
  box.text.alignment = align;
  box.text.verticalAlignment = valign;
  box.text.typeface = face;
  box.text.insets = { left: 0, right: 0, top: 0, bottom: 0 };
  if (autoFit) {
    box.text.autoFit = autoFit;
  }
  if (listStyle) {
    box.text.style = "list";
  }
}

function addText(
  slide,
  slideNo,
  text,
  x,
  y,
  w,
  h,
  {
    size = 22,
    color = INK,
    bold = false,
    face = BODY_FACE,
    align = "left",
    valign = "top",
    fill = TRANSPARENT,
    line = TRANSPARENT,
    lineWidth = 0,
    autoFit = null,
    listStyle = false,
    checkFit = true,
    role = "text",
  } = {},
) {
  if (!checkFit && textLineCount(text) > 1) {
    throw new Error("checkFit=false is only allowed for single-line headers, footers, and captions.");
  }
  if (checkFit) {
    assertTextFits(text, h, size, role);
  }
  const box = addShape(slide, "rect", x, y, w, h, fill, line, lineWidth);
  applyTextStyle(box, text, size, color, bold, face, align, valign, autoFit, listStyle);
  recordText(slideNo, box, role, text, x, y, w, h);
  return box;
}

async function addImage(slide, slideNo, config, position, role, sourcePath = null) {
  const image = slide.images.add(await normalizeImageConfig(config));
  image.position = position;
  recordImage(slideNo, image, role, sourcePath || config.path || config.uri || "inline-data-url", position.left, position.top, position.width, position.height);
  return image;
}

async function addPlate(slide, slideNo, opacityPanel = false) {
  slide.background.fill = "#FCFAF5";
  addShape(slide, "rect", 0, 0, W, H, "#FCFAF5", TRANSPARENT, 0, { slideNo, role: "base background" });
  addShape(slide, "rect", 0, 0, 22, H, "#20C997", TRANSPARENT, 0, { slideNo, role: "left accent band" });
  addShape(slide, "rect", 22, 0, 58, H, "#E8F8F2", TRANSPARENT, 0, { slideNo, role: "left accent wash" });
  addShape(slide, "ellipse", 924, -96, 420, 420, "#DDF6EC", TRANSPARENT, 0, { slideNo, role: "top right halo" });
  addShape(slide, "ellipse", 1038, 38, 178, 178, "#F3E7B6", TRANSPARENT, 0, { slideNo, role: "top right halo small" });
  addShape(slide, "ellipse", 972, 474, 356, 356, "#F6EFE0", TRANSPARENT, 0, { slideNo, role: "bottom right halo" });
  addShape(slide, "rect", 96, 92, 1088, 548, "#FFFFFFE8", TRANSPARENT, 0, { slideNo, role: "content canvas" });
  addShape(slide, "rect", 96, 92, 1088, 548, TRANSPARENT, "#D9DDD4", 1, { slideNo, role: "content canvas outline" });
  addShape(slide, "rect", 96, 622, 1088, 1, "#E4E6DE", TRANSPARENT, 0, { slideNo, role: "footer rule" });
  if (opacityPanel) {
    addShape(slide, "rect", 0, 0, W, H, "#FFFFFFB8", TRANSPARENT, 0, { slideNo, role: "plate readability overlay" });
  }
}

function addHeader(slide, slideNo, kicker, idx, total) {
  addText(slide, slideNo, String(kicker || "").toUpperCase(), 64, 34, 430, 24, {
    size: 13,
    color: ACCENT_DARK,
    bold: true,
    face: MONO_FACE,
    checkFit: false,
    role: "header",
  });
  addText(slide, slideNo, `${String(idx).padStart(2, "0")} / ${String(total).padStart(2, "0")}`, 1114, 34, 104, 24, {
    size: 13,
    color: ACCENT_DARK,
    bold: true,
    face: MONO_FACE,
    align: "right",
    checkFit: false,
    role: "header",
  });
  addShape(slide, "rect", 64, 64, 1152, 2, INK, TRANSPARENT, 0, { slideNo, role: "header rule" });
  addShape(slide, "ellipse", 57, 57, 16, 16, ACCENT, INK, 2, { slideNo, role: "header marker" });
}

function addTitleBlock(slide, slideNo, title, subtitle = null, x = 64, y = 86, w = 780, dark = false) {
  const titleColor = dark ? PAPER : INK;
  const bodyColor = dark ? PAPER : GRAPHITE;
  addText(slide, slideNo, title, x, y, w, 142, {
    size: 40,
    color: titleColor,
    bold: true,
    face: TITLE_FACE,
    role: "title",
  });
  if (subtitle) {
    addText(slide, slideNo, subtitle, x + 2, y + 148, Math.min(w, 720), 70, {
      size: 19,
      color: bodyColor,
      face: BODY_FACE,
      role: "subtitle",
    });
  }
}

function addIconBadge(slide, slideNo, x, y, accent = ACCENT, kind = "signal") {
  addShape(slide, "ellipse", x, y, 54, 54, PAPER_96, INK, 1.2, { slideNo, role: "icon badge" });
  if (kind === "flow") {
    addShape(slide, "ellipse", x + 13, y + 18, 10, 10, accent, INK, 1, { slideNo, role: "icon glyph" });
    addShape(slide, "ellipse", x + 31, y + 27, 10, 10, accent, INK, 1, { slideNo, role: "icon glyph" });
    addShape(slide, "rect", x + 22, y + 25, 19, 3, INK, TRANSPARENT, 0, { slideNo, role: "icon glyph" });
  } else if (kind === "layers") {
    addShape(slide, "roundRect", x + 13, y + 15, 26, 13, accent, INK, 1, { slideNo, role: "icon glyph" });
    addShape(slide, "roundRect", x + 18, y + 24, 26, 13, GOLD, INK, 1, { slideNo, role: "icon glyph" });
    addShape(slide, "roundRect", x + 23, y + 33, 20, 10, CORAL, INK, 1, { slideNo, role: "icon glyph" });
  } else {
    addShape(slide, "rect", x + 16, y + 29, 6, 12, accent, TRANSPARENT, 0, { slideNo, role: "icon glyph" });
    addShape(slide, "rect", x + 25, y + 21, 6, 20, accent, TRANSPARENT, 0, { slideNo, role: "icon glyph" });
    addShape(slide, "rect", x + 34, y + 14, 6, 27, accent, TRANSPARENT, 0, { slideNo, role: "icon glyph" });
  }
}

function addCard(slide, slideNo, x, y, w, h, label, body, { accent = ACCENT, fill = PAPER_96, line = INK, iconKind = "signal" } = {}) {
  if (h < 156) {
    throw new Error(`Card is too short for editable pro-deck copy: height=${h.toFixed(1)}, minimum=156.`);
  }
  addShape(slide, "roundRect", x, y, w, h, fill, line, 1.2, { slideNo, role: `card panel: ${label}` });
  addShape(slide, "rect", x, y, 8, h, accent, TRANSPARENT, 0, { slideNo, role: `card accent: ${label}` });
  addIconBadge(slide, slideNo, x + 22, y + 24, accent, iconKind);
  addText(slide, slideNo, label, x + 88, y + 22, w - 108, 28, {
    size: 15,
    color: ACCENT_DARK,
    bold: true,
    face: MONO_FACE,
    role: "card label",
  });
  const wrapped = wrapText(body, Math.max(28, Math.floor(w / 13)));
  const bodyY = y + 86;
  const bodyH = h - (bodyY - y) - 22;
  if (bodyH < 54) {
    throw new Error(`Card body area is too short: height=${bodyH.toFixed(1)}, cardHeight=${h.toFixed(1)}, label=${JSON.stringify(label)}.`);
  }
  addText(slide, slideNo, wrapped, x + 24, bodyY, w - 48, bodyH, {
    size: 17,
    color: INK,
    face: BODY_FACE,
    role: `card body: ${label}`,
  });
}

function addMetricCard(slide, slideNo, x, y, w, h, metric, label, note = null, accent = ACCENT) {
  if (h < 132) {
    throw new Error(`Metric card is too short for editable pro-deck copy: height=${h.toFixed(1)}, minimum=132.`);
  }
  addShape(slide, "roundRect", x, y, w, h, PAPER_96, INK, 1.2, { slideNo, role: `metric panel: ${label}` });
  addShape(slide, "rect", x, y, w, 7, accent, TRANSPARENT, 0, { slideNo, role: `metric accent: ${label}` });
  addText(slide, slideNo, metric, x + 22, y + 24, w - 44, 54, {
    size: 34,
    color: INK,
    bold: true,
    face: TITLE_FACE,
    role: "metric value",
  });
  addText(slide, slideNo, label, x + 24, y + 82, w - 48, 38, {
    size: 16,
    color: GRAPHITE,
    face: BODY_FACE,
    role: "metric label",
  });
  if (note) {
    addText(slide, slideNo, note, x + 24, y + h - 42, w - 48, 22, {
      size: 10,
      color: MUTED,
      face: BODY_FACE,
      role: "metric note",
    });
  }
}

function addNotes(slide, body, sourceKeys) {
  const sourceLines = (sourceKeys || []).map((key) => `- ${SOURCES[key] || key}`).join("\n");
  slide.speakerNotes.setText(`${body || ""}\n\n[Sources]\n${sourceLines}`);
}

function addReferenceCaption(slide, slideNo) {
  addText(
    slide,
    slideNo,
    "Source: arXiv:2604.14148 and the official Seedance 2.0 product page cited in the paper.",
    64,
    674,
    980,
    22,
    {
      size: 10,
      color: MUTED,
      face: BODY_FACE,
      checkFit: false,
      role: "caption",
    },
  );
}

async function slideCover(presentation) {
  const slideNo = 1;
  const data = SLIDES[0];
  const slide = presentation.slides.add();
  await addPlate(slide, slideNo);
  addShape(slide, "rect", 0, 0, W, H, "#FFFFFFCC", TRANSPARENT, 0, { slideNo, role: "cover contrast overlay" });
  addShape(slide, "rect", 64, 86, 7, 455, ACCENT, TRANSPARENT, 0, { slideNo, role: "cover accent rule" });
  addText(slide, slideNo, data.kicker, 86, 88, 520, 26, {
    size: 13,
    color: ACCENT_DARK,
    bold: true,
    face: MONO_FACE,
    role: "kicker",
  });
  addText(slide, slideNo, data.title, 82, 130, 785, 184, {
    size: 48,
    color: INK,
    bold: true,
    face: TITLE_FACE,
    role: "cover title",
  });
  addText(slide, slideNo, data.subtitle, 86, 326, 610, 86, {
    size: 20,
    color: GRAPHITE,
    face: BODY_FACE,
    role: "cover subtitle",
  });
  addShape(slide, "roundRect", 86, 456, 390, 92, PAPER_96, INK, 1.2, { slideNo, role: "cover moment panel" });
  addText(slide, slideNo, data.moment || "Replace with core idea", 112, 478, 336, 40, {
    size: 23,
    color: INK,
    bold: true,
    face: TITLE_FACE,
    role: "cover moment",
  });
  addReferenceCaption(slide, slideNo);
  addNotes(slide, data.notes, data.sources);
}

async function slideCards(presentation, idx) {
  const data = SLIDES[idx - 1];
  const slide = presentation.slides.add();
  await addPlate(slide, idx);
  addShape(slide, "rect", 0, 0, W, H, "#FFFFFFB8", TRANSPARENT, 0, { slideNo: idx, role: "content contrast overlay" });
  addHeader(slide, idx, data.kicker, idx, SLIDES.length);
  addTitleBlock(slide, idx, data.title, data.subtitle, 64, 86, 760);
  const cards = data.cards?.length
    ? data.cards
    : [
        ["Replace", "Add a specific, sourced point for this slide."],
        ["Author", "Use native PowerPoint chart objects for charts; use deterministic geometry for cards and callouts."],
        ["Verify", "Render previews, inspect them at readable size, and fix actionable layout issues within 3 total render loops."],
      ];
  const cols = Math.min(3, cards.length);
  const cardW = (1114 - (cols - 1) * 24) / cols;
  const iconKinds = ["signal", "flow", "layers"];
  for (let cardIdx = 0; cardIdx < cols; cardIdx += 1) {
    const [label, body] = cards[cardIdx];
    const x = 84 + cardIdx * (cardW + 24);
    addCard(slide, idx, x, 394, cardW, 208, label, body, { iconKind: iconKinds[cardIdx % iconKinds.length] });
  }
  addReferenceCaption(slide, idx);
  addNotes(slide, data.notes, data.sources);
}

async function slideMetrics(presentation, idx) {
  const data = SLIDES[idx - 1];
  const slide = presentation.slides.add();
  await addPlate(slide, idx);
  addShape(slide, "rect", 0, 0, W, H, "#FFFFFFBD", TRANSPARENT, 0, { slideNo: idx, role: "metrics contrast overlay" });
  addHeader(slide, idx, data.kicker, idx, SLIDES.length);
  addTitleBlock(slide, idx, data.title, data.subtitle, 64, 86, 700);
  const metrics = data.metrics || [
    ["00", "Replace metric", "Source"],
    ["00", "Replace metric", "Source"],
    ["00", "Replace metric", "Source"],
  ];
  const accents = [ACCENT, GOLD, CORAL];
  for (let metricIdx = 0; metricIdx < Math.min(3, metrics.length); metricIdx += 1) {
    const [metric, label, note] = metrics[metricIdx];
    addMetricCard(slide, idx, 92 + metricIdx * 370, 404, 330, 174, metric, label, note, accents[metricIdx % accents.length]);
  }
  addReferenceCaption(slide, idx);
  addNotes(slide, data.notes, data.sources);
}

async function createDeck() {
  await ensureDirs();
  if (!SLIDES.length) {
    throw new Error("SLIDES must contain at least one slide.");
  }
  const presentation = Presentation.create({ slideSize: { width: W, height: H } });
  await slideCover(presentation);
  for (let idx = 2; idx <= SLIDES.length; idx += 1) {
    const data = SLIDES[idx - 1];
    if (data.metrics) {
      await slideMetrics(presentation, idx);
    } else {
      await slideCards(presentation, idx);
    }
  }
  return presentation;
}

async function saveBlobToFile(blob, filePath) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  await fs.writeFile(filePath, bytes);
}

async function writeInspectArtifact(presentation) {
  inspectRecords.unshift({
    kind: "deck",
    id: DECK_ID,
    slideCount: presentation.slides.count,
    slideSize: { width: W, height: H },
  });
  presentation.slides.items.forEach((slide, index) => {
    inspectRecords.splice(index + 1, 0, {
      kind: "slide",
      slide: index + 1,
      id: slide?.id || `slide-${index + 1}`,
    });
  });
  const lines = inspectRecords.map((record) => JSON.stringify(record)).join("\n") + "\n";
  await fs.writeFile(INSPECT_PATH, lines, "utf8");
}

async function currentRenderLoopCount() {
  const logPath = path.join(VERIFICATION_DIR, "render_verify_loops.ndjson");
  if (!(await pathExists(logPath))) return 0;
  const previous = await fs.readFile(logPath, "utf8");
  return previous.split(/\r?\n/).filter((line) => line.trim()).length;
}

async function nextRenderLoopNumber() {
  return (await currentRenderLoopCount()) + 1;
}

async function appendRenderVerifyLoop(presentation, previewPaths, pptxPath) {
  const logPath = path.join(VERIFICATION_DIR, "render_verify_loops.ndjson");
  const priorCount = await currentRenderLoopCount();
  const record = {
    kind: "render_verify_loop",
    deckId: DECK_ID,
    loop: priorCount + 1,
    maxLoops: MAX_RENDER_VERIFY_LOOPS,
    capReached: priorCount + 1 >= MAX_RENDER_VERIFY_LOOPS,
    timestamp: new Date().toISOString(),
    slideCount: presentation.slides.count,
    previewCount: previewPaths.length,
    previewDir: PREVIEW_DIR,
    inspectPath: INSPECT_PATH,
    pptxPath,
  };
  await fs.appendFile(logPath, JSON.stringify(record) + "\n", "utf8");
  return record;
}

async function verifyAndExport(presentation) {
  await ensureDirs();
  const nextLoop = await nextRenderLoopNumber();
  if (nextLoop > MAX_RENDER_VERIFY_LOOPS) {
    throw new Error(
      `Render/verify/fix loop cap reached: ${MAX_RENDER_VERIFY_LOOPS} total renders are allowed. ` +
        "Do not rerender; note any remaining visual issues in the final response.",
    );
  }
  await writeInspectArtifact(presentation);
  const previewPaths = [];
  for (let idx = 0; idx < presentation.slides.items.length; idx += 1) {
    const slide = presentation.slides.items[idx];
    const preview = await presentation.export({ slide, format: "png", scale: 1 });
    const previewPath = path.join(PREVIEW_DIR, `slide-${String(idx + 1).padStart(2, "0")}.png`);
    await saveBlobToFile(preview, previewPath);
    previewPaths.push(previewPath);
  }
  const pptxBlob = await PresentationFile.exportPptx(presentation);
  const pptxPath = path.join(OUT_DIR, "output.pptx");
  await pptxBlob.save(pptxPath);
  const loopRecord = await appendRenderVerifyLoop(presentation, previewPaths, pptxPath);
  return { pptxPath, loopRecord };
}

const presentation = await createDeck();
const result = await verifyAndExport(presentation);
console.log(result.pptxPath);

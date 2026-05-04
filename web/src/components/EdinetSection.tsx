import { useState } from "react";
import type { ReportData } from "../types";

type EdinetData = NonNullable<ReportData["edinet"]>;

// ── Parsers ──────────────────────────────────────────────

// Decode HTML entities — defense-in-depth against any stray &amp; / &lt; / &gt; etc
// from older DB rows that haven't been backfilled, or new filings before the
// parser decodes them. Uses a lightweight static map + numeric entity support.
function decodeEntities(s: string): string {
  if (!s || s.indexOf("&") === -1) return s;
  return s
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&nbsp;/g, " ")
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(parseInt(n, 10)))
    .replace(/&#x([0-9a-fA-F]+);/g, (_, n) => String.fromCodePoint(parseInt(n, 16)));
}

function stripHeader(text: string): string {
  // Remove leading "３ 【事業の内容】" / "３【配当政策】" etc
  const stripped = text.replace(/^\s*[０-９\d]+\s*[【「][^】」]+[】」]\s*/, "").trim();
  return decodeEntities(stripped);
}

// Extract the title from a chunk of text — stops at common body-starting Japanese words.
// Skips matches at the very start (they may be part of the title itself, e.g. "海外事業の展開" + "海外での...")
function extractTitle(chunk: string): string {
  const bodyStartRe = /(当(?:社|グループ|期|本|行|事業年度)|本(?:社|年度|グループ|制度)|世界|近年|昨今|現在|有価証券|以下|連結|海外|国内|また|なお|例えば|一方|しかし|特に|これら|同社|同グループ)/g;
  const matches = Array.from(chunk.matchAll(bodyStartRe));
  for (const m of matches) {
    if (m.index !== undefined && m.index >= 3 && m.index <= 30) {
      return chunk.slice(0, m.index).replace(/^[\s　]+/, "").trim();
    }
  }
  // Fallback: stop at first 。 or newline, capped at 30 chars
  const idx = chunk.search(/[。\n]/);
  if (idx > 0 && idx <= 30) return chunk.slice(0, idx).trim();
  if (chunk.length <= 22) return chunk.trim();
  return chunk.slice(0, 22).trim() + "…";
}

// Strip cross-references to other 有報 sections before segment extraction.
// Japanese filings often contain refs like 「第５ 経理の状況 １ 連結財務諸表等 (1) 連結財務諸表」
// whose (1)/(2) markers are NOT business segments — they're section numbers.
// We remove these bracketed references and common bare-reference phrases so the
// splitter only sees real segment markers.
function stripCrossReferences(text: string): string {
  let t = text;
  // Bracketed refs containing reference keywords
  t = t.replace(/「[^」]*(?:第[０-９\d]+\s*[経決事情]|連結財務諸表|四半期報告書|有価証券報告書|注記)[^」]*」/g, "");
  // Bare "第X〜" reference clauses (less common, but occurs outside brackets)
  t = t.replace(/第[０-９\d]+\s*[経決事情][^。]*?(?:連結財務諸表|注記)[^。]*?。/g, "");
  return t;
}

// Keywords whose presence as a segment "title" means it's actually a cross-reference
// to another 有報 section, not a real business segment. These should be filtered out.
const SEGMENT_BLOCKLIST = /^(?:連結財務諸表|注記|経理の状況|財務諸表|セグメント情報|設備の状況|事業の状況)/;

// Splits text by Japanese numbered markers: (1), （１）, ①〜⑳
// Prefers paren style; falls back to circled digits only if no paren markers exist
// This avoids mixing hierarchical levels (e.g. Toyota's (1)→①→② nesting)
function splitByNumberedItems(rawText: string): { marker: string; title: string; body: string }[] {
  const text = stripCrossReferences(rawText);
  const parenRe = /(?:[\s　。]|^)([(（][0-9０-９]+[)）])/g;
  const circledRe = /(?:[\s　。]|^)([①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳])/g;

  const collect = (re: RegExp): { idx: number; marker: string }[] => {
    const out: { idx: number; marker: string }[] = [];
    let m: RegExpExecArray | null;
    while ((m = re.exec(text)) !== null) {
      out.push({ idx: m.index + (m[0].length - m[1].length), marker: m[1] });
    }
    return out;
  };

  const parenHits = collect(parenRe);
  const indices = parenHits.length >= 2 ? parenHits : collect(circledRe);

  if (indices.length < 2) return [];

  const items: { marker: string; title: string; body: string }[] = [];
  for (let i = 0; i < indices.length; i++) {
    const start = indices[i].idx + indices[i].marker.length;
    const end = i + 1 < indices.length ? indices[i + 1].idx : text.length;
    const chunk = text.slice(start, end).trim();
    const title = extractTitle(chunk);
    const body = chunk.slice(title.replace(/…$/, "").length).replace(/^[。\s　]+/, "").trim();
    // Reject items whose title matches cross-reference keywords (e.g. 連結財務諸表)
    if (SEGMENT_BLOCKLIST.test(title)) continue;
    // Reject items with no real body (just an empty marker)
    if (!title || title.length < 2) continue;
    items.push({ marker: indices[i].marker, title, body });
  }
  return items;
}

// Extract monetary / percentage numbers from text
function extractStats(text: string): { label: string; value: string }[] {
  const stats: { label: string; value: string }[] = [];
  const addIfFound = (label: string, re: RegExp) => {
    const m = text.match(re);
    if (m) stats.push({ label, value: m[1] });
  };
  addIfFound("年間配当金", /年間[のを\s]*配当金[^0-9０-９]*([0-9０-９,、.]+\s*円)/);
  addIfFound("中間配当", /中間配当[^0-9０-９]*?([0-9０-９,、.]+\s*円)/);
  addIfFound("期末配当", /期末配当[^0-9０-９]*?([0-9０-９,、.]+\s*円)/);
  addIfFound("配当性向", /配当性向[^0-9０-９]*?([0-9０-９.]+\s*[％%])/);
  addIfFound("連結子会社", /連結子会社[^0-9０-９]*?([0-9０-９]+\s*社)/);
  addIfFound("関連会社", /関連会社[^0-9０-９]*?([0-9０-９]+\s*社)/);
  // dedupe
  const seen = new Set<string>();
  return stats.filter(s => {
    if (seen.has(s.label)) return false;
    seen.add(s.label);
    return true;
  });
}

function firstSentence(text: string, max = 120): string {
  const stripped = text.replace(/\s+/g, "").trim();
  const idx = stripped.indexOf("。");
  if (idx > 0 && idx < max * 1.5) return stripped.slice(0, idx + 1);
  return stripped.slice(0, max) + (stripped.length > max ? "…" : "");
}

// ── Render helpers ───────────────────────────────────────

function StatChip({ label, value }: { label: string; value: string }) {
  return (
    <div className="inline-flex flex-col items-start px-2.5 py-1.5 bg-accent-light border border-accent/20 rounded">
      <span className="text-[9px] text-text-muted leading-none">{label}</span>
      <span className="font-mono text-[12px] font-semibold text-accent mt-0.5 leading-none">{value}</span>
    </div>
  );
}

function ItemCard({ marker, title, body, defaultOpen = false }: { marker: string; title: string; body: string; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="border border-border-light rounded overflow-hidden">
      <button
        onClick={() => setOpen(!open)}
        className="w-full flex items-center gap-2 px-2.5 py-2 text-left hover:bg-surface-hover transition-colors"
      >
        <span className="text-[10px] font-mono text-text-muted flex-shrink-0 min-w-[24px]">{marker}</span>
        <span className="text-[11px] font-medium text-text-primary flex-1">{title}</span>
        <span className="text-[10px] text-text-muted flex-shrink-0">{open ? "−" : "＋"}</span>
      </button>
      {open && body && (
        <div className="px-3 py-2 text-[11px] text-text-secondary leading-relaxed bg-[#FCFCFA] border-t border-border-light whitespace-pre-line">
          {body}
        </div>
      )}
    </div>
  );
}

// ── Business description ───────────────────────────────────

// Heuristic to score whether a sentence describes actual business content
// (vs. parent-subsidiary structure boilerplate or a navigation/meta sentence).
// Higher score = better summary candidate.
function businessScore(s: string): number {
  if (!s || s.length < 30) return -10;  // too short → meta/navigation
  let score = 0;

  // STRONG POSITIVE — explicit business-declaration phrases override structure penalty
  const hasExplicitBizDeclaration = /主たる業務|主な事業内容|主とする事業|主としており/.test(s);
  if (hasExplicitBizDeclaration) {
    score += 6;
  } else {
    // Apply structure penalty only when the sentence doesn't already declare business
    if (/連結子会社|持分法適用|関係会社.{0,20}社.{0,20}で構成|当社グループは.*で構成/.test(s)) score -= 4;
  }

  // Accounting/meta content (Toyota-style IFRS declaration)
  if (/IFRS|日本基準|会計方針|連結財務諸表.*作成|提出会社/.test(s)) score -= 4;

  // Navigation/cross-reference sentences
  if (/においても同様|以下のとおりであり|次のとおりで|上記のとおり/.test(s)) score -= 5;

  // Mission/philosophy only (without actual business activity)
  if (/企業理念|経営理念|合言葉|ミッション|ビジョン/.test(s) && score <= 0 && !hasExplicitBizDeclaration) score -= 2;

  // Business activity verbs — what the company actually does
  if (/を販売|を製造|を提供して|サービスを提供|業を営|事業を展開|事業を行って|製造及び販売|製造・販売|商品を/.test(s)) score += 4;
  if (/製品|商品|サービス|ソリューション/.test(s)) score += 1;
  if (/セグメント|報告セグメント|事業区分/.test(s)) score += 2;
  // Named industry / category words often signal business content
  if (/自動車|半導体|医薬品|食品|電気機器|化学|小売|不動産|金融|通信|運輸|物流|エネルギー/.test(s)) score += 1;
  return score;
}

function findBusinessSummary(body: string): string {
  // Return a complete sentence (no mid-sentence truncation). Japanese 有報
  // sentences end with 。 so splitting on 。 naturally bounds them.
  const sentences = body.split(/(?<=。)/).map(s => s.trim()).filter(s => s.length > 15);
  if (sentences.length === 0) return "";

  // Score each candidate in the first ~8 sentences
  const candidates = sentences.slice(0, 8).map((s, i) => ({
    s, i, score: businessScore(s) - i * 0.3,
  }));
  candidates.sort((a, b) => b.score - a.score);

  // Use the best-scoring sentence if positive
  if (candidates[0] && candidates[0].score >= 2) {
    return candidates[0].s;
  }

  // Fallback: first 2 sentences joined
  return sentences.slice(0, 2).join("");
}

function BusinessDescription({ text }: { text: string }) {
  const body = stripHeader(text);
  const stats = extractStats(body);
  const summary = findBusinessSummary(body);
  const segments = splitByNumberedItems(body);
  const [showFull, setShowFull] = useState(false);

  // Only offer "全文を表示" when there's more content than the summary
  const hasMore = body.length > summary.length + 40;

  return (
    <div className="space-y-2">
      {stats.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {stats.map(s => <StatChip key={s.label} {...s} />)}
        </div>
      )}

      <div className="text-[11px] text-text-primary leading-relaxed border-l-2 border-accent pl-2 py-0.5">
        {summary}
        {hasMore && !showFull && (
          <button
            onClick={() => setShowFull(true)}
            className="ml-1 text-[10px] text-accent hover:underline font-medium"
          >
            全文を表示 →
          </button>
        )}
      </div>

      {showFull && (
        <div className="text-[11px] text-text-secondary leading-relaxed whitespace-pre-line bg-[#FCFCFA] border border-border-light rounded p-3">
          <div className="flex items-center justify-between mb-2">
            <span className="text-[9px] text-text-muted uppercase tracking-wider font-semibold">全文</span>
            <button
              onClick={() => setShowFull(false)}
              className="text-[10px] text-text-muted hover:text-text-primary"
            >
              閉じる ✕
            </button>
          </div>
          {body}
        </div>
      )}

      {segments.length > 0 && (
        <div className="space-y-1">
          <div className="text-[10px] text-text-muted font-medium">事業セグメント</div>
          {segments.map((s, i) => (
            <ItemCard key={i} marker={s.marker} title={s.title} body={s.body} defaultOpen={i === 0} />
          ))}
        </div>
      )}
    </div>
  );
}

// ── Dividend policy ───────────────────────────────────────

function DividendPolicy({ text }: { text: string }) {
  const body = stripHeader(text);
  const stats = extractStats(body);
  const principle = firstSentence(body, 150);
  // Rest: strip the principle sentence and the decision-table boilerplate tail
  const rest = body.slice(principle.replace(/…$/, "").length).trim();
  const restClean = rest.split(/決議年月日|取締役会決議|なお、当事業年度/)[0].trim();

  return (
    <div className="space-y-2">
      {stats.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {stats.map(s => <StatChip key={s.label} {...s} />)}
        </div>
      )}

      <div>
        <div className="text-[10px] text-text-muted font-medium mb-1">基本方針</div>
        <div className="text-[11px] text-text-primary leading-relaxed border-l-2 border-accent pl-2 py-0.5">
          {principle}
        </div>
      </div>

      {restClean && restClean.length > 20 && (
        <details className="group">
          <summary className="text-[10px] text-accent font-medium cursor-pointer hover:underline list-none flex items-center gap-1">
            <span className="group-open:rotate-90 transition-transform inline-block">▶</span> 詳細を表示
          </summary>
          <p className="text-[11px] text-text-secondary leading-relaxed mt-1 pl-3 whitespace-pre-line">
            {restClean}
          </p>
        </details>
      )}
    </div>
  );
}

// ── Business risks ────────────────────────────────────────

function BusinessRisks({ text }: { text: string }) {
  const body = stripHeader(text);
  const items = splitByNumberedItems(body);
  // Intro is text before the first numbered item
  const intro = items.length > 0
    ? body.slice(0, body.indexOf(items[0].marker)).trim()
    : body;

  if (items.length === 0) {
    // Fallback: no numbered structure
    return <p className="text-[11px] text-text-secondary leading-relaxed whitespace-pre-line">{body}</p>;
  }

  return (
    <div className="space-y-2">
      {intro && intro.length > 20 && (
        <p className="text-[10px] text-text-muted leading-relaxed italic">
          {firstSentence(intro, 180)}
        </p>
      )}

      <div className="space-y-1">
        {items.map((r, i) => (
          <ItemCard key={i} marker={r.marker} title={r.title} body={r.body} />
        ))}
      </div>
    </div>
  );
}

// ── Main section ──────────────────────────────────────────

type Tab = "desc" | "dividend" | "risks";

export default function EdinetSection({ data }: { data: EdinetData }) {
  const tabs: { key: Tab; label: string; text?: string }[] = [
    { key: "desc",     label: "事業内容",         text: data.description },
    { key: "dividend", label: "配当方針",         text: data.dividendPolicy },
    { key: "risks",    label: "事業等のリスク",   text: data.risks },
  ].filter(t => t.text && t.text.trim().length > 20) as { key: Tab; label: string; text: string }[];

  const [tab, setTab] = useState<Tab>(tabs[0]?.key || "desc");
  const active = tabs.find(t => t.key === tab);

  if (tabs.length === 0 && !data.employees) return null;

  return (
    <div className="mb-3 bg-surface border border-border-light rounded overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-border-light bg-[#FAFAF8]">
        <span className="text-[11px] font-semibold">有価証券報告書 — 定性情報</span>
        <div className="flex items-center gap-2 text-[10px] text-text-muted">
          {data.employees && <span>従業員 <span className="font-mono text-text-secondary">{data.employees.toLocaleString()}人</span></span>}
          {data.filingDate && <span className="font-mono">{data.filingDate}</span>}
        </div>
      </div>

      {/* Tabs */}
      {tabs.length > 0 && (
        <div className="flex border-b border-border-light bg-[#FAFAF8]">
          {tabs.map(t => (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={`px-3 py-1.5 text-[11px] font-medium border-b-2 transition-colors ${
                tab === t.key
                  ? "border-[#1A1A1A] text-text-primary"
                  : "border-transparent text-text-muted hover:text-text-secondary"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      )}

      {/* Body */}
      {active && (
        <div className="p-3">
          {active.key === "desc" && <BusinessDescription text={active.text!} />}
          {active.key === "dividend" && <DividendPolicy text={active.text!} />}
          {active.key === "risks" && <BusinessRisks text={active.text!} />}
        </div>
      )}
    </div>
  );
}

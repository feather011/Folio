import type { WorkspaceBlocks } from "./page-link-schema";

type MarkdownParser = { tryParseMarkdownToBlocks(markdown: string): unknown[] };
type RichBlock = { id: string; type: "mathBlock" | "folioMermaid"; props: Record<string, string>; content: Array<{ type: "text"; text: string; styles: Record<string, never> }>; children: [] };
type Placeholder = { token: string; kind: "mathBlock" | "folioMermaid" | "math"; source: string };

const inlineMath = /(?<!\\)(?<!\$)\$([^$\r\n]+?)\$(?!\$)/g;

function makeToken(id: string, index: number) { return `FOLIORICHCONTENT${id}${index}END`; }

function exactCodeDelimiter(value: string, delimiter: string, from: number) {
  let index = value.indexOf(delimiter, from);
  while (index >= 0) {
    if (value[index - 1] !== "`" && value[index + delimiter.length] !== "`") return index;
    index = value.indexOf(delimiter, index + delimiter.length);
  }
  return -1;
}

function replaceInlineMathOutsideCode(
  value: string,
  replace: (whole: string, source: string) => string,
  activeCodeDelimiter: string | null,
) {
  let cursor = 0;
  let output = "";
  while (cursor < value.length) {
    if (activeCodeDelimiter) {
      const end = exactCodeDelimiter(value, activeCodeDelimiter, cursor);
      if (end < 0) return { text: output + value.slice(cursor), codeDelimiter: activeCodeDelimiter };
      output += value.slice(cursor, end + activeCodeDelimiter.length);
      cursor = end + activeCodeDelimiter.length;
      activeCodeDelimiter = null;
      continue;
    }
    const start = value.indexOf("`", cursor);
    if (start < 0) return { text: output + value.slice(cursor).replace(inlineMath, replace), codeDelimiter: null };
    const run = /^`+/.exec(value.slice(start))?.[0] ?? "`";
    const end = exactCodeDelimiter(value, run, start + run.length);
    output += value.slice(cursor, start).replace(inlineMath, replace);
    if (end < 0) return { text: output + value.slice(start), codeDelimiter: run };
    output += value.slice(start, end + run.length);
    cursor = end + run.length;
  }
  return { text: output, codeDelimiter: activeCodeDelimiter };
}

function sourceText(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(sourceText).join("");
  if (typeof value !== "object" || value === null) return "";
  if ("type" in value && value.type === "text" && "text" in value && typeof value.text === "string") return value.text;
  if ("content" in value) return sourceText(value.content);
  return "";
}

function replaceRichBlocks(markdown: string, id: string, placeholders: Placeholder[]): string {
  const lines = markdown.split(/(?<=\n)/);
  const out: string[] = [];
  let fence: { marker: "`" | "~"; length: number } | null = null;
  let inlineCodeDelimiter: string | null = null;
  let index = 0;
  for (let line = 0; line < lines.length;) {
    const value = lines[line];
    const fenceMatch = /^ {0,3}(`{3,}|~{3,})([^\r\n]*)(?:\r?\n)?$/.exec(value);
    if (fence) {
      const close = fenceMatch && fenceMatch[1][0] === fence.marker && fenceMatch[1].length >= fence.length
        && !fenceMatch[2].trim();
      if (close) fence = null;
      out.push(value);
      line++;
      continue;
    }
    const mermaid = fenceMatch && fenceMatch[1][0] === "`" && /^\s*mermaid\s*$/i.test(fenceMatch[2]);
    const displayMath = /^\$\$[ \t]*\r?\n$/.test(value);
    const oneLineMath = /^\$\$(.+)\$\$[ \t]*(?:\r?\n)?$/.exec(value);
    if (oneLineMath) {
      const token = makeToken(id, index++);
      placeholders.push({ token, kind: "mathBlock", source: oneLineMath[1] });
      out.push(`\n${token}\n`);
      line++;
      continue;
    }
    if (mermaid || displayMath) {
      const body: string[] = [];
      const close = mermaid
        ? (candidate: string) => {
          const match = /^ {0,3}(`{3,})([^\r\n]*)(?:\r?\n)?$/.exec(candidate);
          return !!match && match[1].length >= fenceMatch[1].length && !match[2].trim();
        }
        : (candidate: string) => /^\$\$[ \t]*(?:\r?\n)?$/.test(candidate);
      line++;
      while (line < lines.length && !close(lines[line])) body.push(lines[line++]);
      if (line === lines.length) {
        out.push(value, ...body);
        continue;
      }
      line++;
      const source = body.join("").replace(/\r?\n$/, "");
      const token = makeToken(id, index++);
      placeholders.push({ token, kind: mermaid ? "folioMermaid" : "mathBlock", source });
      out.push(`\n${token}\n`);
      continue;
    }
    if (fenceMatch) {
      fence = { marker: fenceMatch[1][0] as "`" | "~", length: fenceMatch[1].length };
      out.push(value);
      line++;
      continue;
    }
    if (!displayMath) {
      const replaced = replaceInlineMathOutsideCode(value, (whole, source: string) => {
        const token = makeToken(id, index++);
        placeholders.push({ token, kind: "math", source });
        return token;
      }, inlineCodeDelimiter);
      inlineCodeDelimiter = replaced.codeDelimiter;
      out.push(replaced.text);
    } else out.push(value);
    line++;
  }
  return out.join("");
}

function richBlock(item: Placeholder): RichBlock {
  const isMermaid = item.kind === "folioMermaid";
  return {
    id: crypto.randomUUID(),
    type: isMermaid ? "folioMermaid" : "mathBlock",
    props: isMermaid ? { label: "" } : {},
    content: [{ type: "text", text: item.source, styles: {} }],
    children: [],
  };
}

function replaceInlineTokens(block: unknown, placeholders: Map<string, Placeholder>): unknown {
  if (Array.isArray(block)) return block.flatMap((value) => replaceInlineTokens(value, placeholders));
  if (typeof block !== "object" || block === null) return block;
  if ("type" in block && block.type === "text" && "text" in block && typeof block.text === "string") {
    const value = block as { type: string; text: string; styles?: Record<string, unknown> };
    const tokens = [...placeholders.values()].filter((item) => item.kind === "math" && value.text.includes(item.token));
    if (!tokens.length) return block;
    const pattern = new RegExp(`(${tokens.map((item) => item.token).join("|")})`, "g");
    return value.text.split(pattern).filter(Boolean).map((part) => {
      const token = placeholders.get(part);
      return token?.kind === "math"
        ? { type: "math", content: token.source }
        : { type: "text", text: part, styles: value.styles ?? {} };
    });
  }
  if ("content" in block) {
    const value = block as Record<string, unknown>;
    const text = sourceText(value.content).trim();
    const placeholder = placeholders.get(text);
    if (placeholder && placeholder.kind !== "math") return richBlock(placeholder);
    return { ...value, content: replaceInlineTokens(value.content, placeholders),
      ...(Array.isArray(value.children) ? { children: replaceInlineTokens(value.children, placeholders) } : {}) };
  }
  if ("children" in block && Array.isArray(block.children)) {
    const value = block as Record<string, unknown>;
    return { ...value, children: replaceInlineTokens(block.children, placeholders) };
  }
  return block;
}

/** Preserve Folio math and Mermaid syntax while delegating ordinary Markdown to BlockNote. */
export function parseRichContentMarkdown(editor: MarkdownParser, markdown: string): WorkspaceBlocks {
  const id = crypto.randomUUID().replaceAll("-", "");
  const placeholders: Placeholder[] = [];
  const prepared = replaceRichBlocks(markdown, id, placeholders);
  const parsed = editor.tryParseMarkdownToBlocks(prepared);
  const byToken = new Map(placeholders.map((item) => [item.token, item]));
  return replaceInlineTokens(parsed, byToken) as WorkspaceBlocks;
}

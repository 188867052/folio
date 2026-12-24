import MarkdownIt from "markdown-it";

export interface Heading {
  id: string;
  level: number;
  text: string;
}

const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: false,
  typographer: false
});

interface RenderEnv {
  headingIndex?: number;
}

const defaultHeadingOpen = md.renderer.rules.heading_open;
md.renderer.rules.heading_open = (tokens, idx, options, env, self) => {
  const renderEnv = env as unknown as RenderEnv;
  const index = renderEnv.headingIndex ?? 0;
  renderEnv.headingIndex = index + 1;
  tokens[idx].attrSet("id", `heading-${index}`);
  tokens[idx].attrSet("class", "md-heading");
  if (defaultHeadingOpen) return defaultHeadingOpen(tokens, idx, options, env, self);
  return self.renderToken(tokens, idx, options);
};

const defaultLinkOpen = md.renderer.rules.link_open;
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet("target", "_blank");
  tokens[idx].attrSet("rel", "noopener noreferrer");
  if (defaultLinkOpen) return defaultLinkOpen(tokens, idx, options, env, self);
  return self.renderToken(tokens, idx, options);
};

export function renderMarkdown(source: string): string {
  return md.render(source || "", { headingIndex: 0 } as never);
}

function inlineText(token: { children?: Array<{ type: string; content: string }> | null; content: string }): string {
  if (token.children && token.children.length > 0) {
    return token.children
      .map((child) => {
        if (child.type === "text" || child.type === "code_inline") return child.content;
        if (child.type === "softbreak" || child.type === "hardbreak") return " ";
        return "";
      })
      .join("")
      .trim();
  }
  return token.content.trim();
}

export function extractHeadings(source: string): Heading[] {
  const tokens = md.parse(source || "", {});
  const headings: Heading[] = [];
  let index = 0;
  for (let i = 0; i < tokens.length; i += 1) {
    const token = tokens[i];
    if (token.type === "heading_open") {
      const level = Number(token.tag.slice(1)) || 1;
      const inline = tokens[i + 1];
      const text = inline ? inlineText(inline) : "";
      headings.push({ id: `heading-${index}`, level, text: text || "（无标题）" });
      index += 1;
    }
  }
  return headings;
}

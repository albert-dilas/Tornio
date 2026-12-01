'use client';

import React from 'react';

function renderInline(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let k = 0;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const raw = match[0];
    if (raw.startsWith('**') && raw.endsWith('**')) {
      nodes.push(
        <strong key={`b-${k++}`} className="font-semibold text-[var(--fg)]">
          {raw.slice(2, -2)}
        </strong>
      );
    } else if (raw.startsWith('`') && raw.endsWith('`')) {
      nodes.push(
        <code
          key={`c-${k++}`}
          className="px-1.5 py-0.5 rounded bg-[var(--surface-muted)] border border-[var(--border)] font-mono text-[0.86em] text-[var(--fg)]"
        >
          {raw.slice(1, -1)}
        </code>
      );
    } else if (raw.startsWith('*') && raw.endsWith('*')) {
      nodes.push(
        <em key={`i-${k++}`} className="italic">
          {raw.slice(1, -1)}
        </em>
      );
    }
    lastIndex = match.index + raw.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

export default function SynthesisMarkdownView({
  content,
  streaming = false,
}: {
  content: string;
  streaming?: boolean;
}) {
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  const elements: React.ReactNode[] = [];

  let i = 0;
  let keyCounter = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const trimmed = raw.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length) i++;
      elements.push(
        <div
          key={`code-${keyCounter++}`}
          className="my-3 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--bg)] overflow-hidden"
        >
          {lang && (
            <div className="px-3 py-1 border-b border-[var(--border)] bg-[var(--surface)] text-[10px] font-mono uppercase tracking-wider text-[var(--fg-muted)]">
              {lang}
            </div>
          )}
          <pre className="p-3 overflow-x-auto text-xs font-mono leading-relaxed text-[var(--fg)]">
            <code>{codeLines.join('\n')}</code>
          </pre>
        </div>
      );
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      elements.push(<hr key={`hr-${keyCounter++}`} className="my-4 border-[var(--border)]" />);
      i++;
      continue;
    }

    // Headings
    if (trimmed.startsWith('### ')) {
      elements.push(
        <h3
          key={`h3-${keyCounter++}`}
          className="text-sm font-semibold text-[var(--fg)] mt-4 mb-1.5 tracking-tight"
        >
          {renderInline(trimmed.slice(4))}
        </h3>
      );
      i++;
      continue;
    }
    if (trimmed.startsWith('## ')) {
      elements.push(
        <h2
          key={`h2-${keyCounter++}`}
          className="text-base font-bold text-[var(--fg)] mt-5 mb-2 pb-1.5 border-b border-[var(--border)] tracking-tight"
        >
          {renderInline(trimmed.slice(3))}
        </h2>
      );
      i++;
      continue;
    }
    if (trimmed.startsWith('# ')) {
      elements.push(
        <h1
          key={`h1-${keyCounter++}`}
          className="text-lg font-bold text-[var(--fg)] mt-2 mb-3 tracking-tight"
        >
          {renderInline(trimmed.slice(2))}
        </h1>
      );
      i++;
      continue;
    }

    // GFM Table
    if (trimmed.startsWith('|') && trimmed.endsWith('|') && trimmed.split('|').length >= 3) {
      const tableRows: string[][] = [];
      while (
        i < lines.length &&
        lines[i].trim().startsWith('|') &&
        lines[i].trim().endsWith('|')
      ) {
        const cols = lines[i]
          .trim()
          .slice(1, -1)
          .split('|')
          .map((c) => c.trim());
        tableRows.push(cols);
        i++;
      }

      const header = tableRows[0] || [];
      const bodyRows = tableRows.slice(1).filter(
        (r) => !r.every((cell) => /^:?-{2,}:?$/.test(cell))
      );

      elements.push(
        <div
          key={`tbl-${keyCounter++}`}
          className="my-3 overflow-x-auto rounded-[var(--radius-control)] border border-[var(--border)]"
        >
          <table className="w-full text-left border-collapse text-xs">
            <thead className="bg-[var(--bg)] border-b border-[var(--border)]">
              <tr>
                {header.map((col, idx) => (
                  <th
                    key={idx}
                    className="px-3 py-2 font-semibold text-[var(--fg)] whitespace-nowrap"
                  >
                    {renderInline(col)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {bodyRows.map((row, rIdx) => (
                <tr key={rIdx} className="hover:bg-[var(--bg)]/60">
                  {row.map((cell, cIdx) => (
                    <td key={cIdx} className="px-3 py-2 text-[var(--fg-muted)] align-top">
                      {renderInline(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Blockquote
    if (trimmed.startsWith('> ')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('> ')) {
        quoteLines.push(lines[i].trim().slice(2));
        i++;
      }
      elements.push(
        <blockquote
          key={`bq-${keyCounter++}`}
          className="my-3 pl-3.5 py-1 border-l-2 border-[var(--accent)] text-xs text-[var(--fg-muted)] italic space-y-1"
        >
          {quoteLines.map((ql, idx) => (
            <p key={idx}>{renderInline(ql)}</p>
          ))}
        </blockquote>
      );
      continue;
    }

    // Unordered or task list
    if (/^[-*]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*]\s+/, ''));
        i++;
      }
      elements.push(
        <ul key={`ul-${keyCounter++}`} className="my-2.5 space-y-1.5 pl-4 list-disc text-sm text-[var(--fg-muted)]">
          {items.map((it, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInline(it)}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ''));
        i++;
      }
      elements.push(
        <ol key={`ol-${keyCounter++}`} className="my-2.5 space-y-1.5 pl-5 list-decimal text-sm text-[var(--fg-muted)]">
          {items.map((it, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInline(it)}
            </li>
          ))}
        </ol>
      );
      continue;
    }

    // Standard paragraph
    const paraLines: string[] = [trimmed];
    i++;
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !/^(#{1,3}\s|[-*]\s|\d+\.\s|>\s|\||```|-{3,}|\*{3,})/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim());
      i++;
    }
    elements.push(
      <p key={`p-${keyCounter++}`} className="my-2 text-sm leading-relaxed text-[var(--fg-muted)]">
        {renderInline(paraLines.join(' '))}
      </p>
    );
  }

  return (
    <div className="tornio-synthesis-reader break-words">
      {elements}
      {streaming && (
        <span
          aria-hidden="true"
          className="inline-block w-2 h-4 ml-0.5 align-middle rounded-xs animate-pulse"
          style={{ backgroundColor: 'var(--accent)' }}
        />
      )}
    </div>
  );
}

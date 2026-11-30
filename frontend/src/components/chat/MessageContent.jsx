import React from 'react';
import { FileText, Download, MapPinned, Square } from 'lucide-react';
import { useApp } from '../../state/AppContext';
import { paths } from '../../lib/router';

// Parses the backend response markers (contract kept identical):
//   [[ZONE:id:nom]]  [[LOT:num:libellé]]  [[CHOIX:texte]]  [[PDF:url:libellé]]
// A LOT belongs to the most recent ZONE in the same message (backend agent.py).
const TAG = /\[\[(ZONE|LOT|CHOIX|PDF):(.*?)\]\]/g;

function splitIdLabel(body) {
  const i = body.indexOf(':');
  return i < 0 ? [body, body] : [body.slice(0, i), body.slice(i + 1)];
}
function splitUrlLabel(body) {
  const i = body.lastIndexOf(':');
  return i < 0 ? [body, body] : [body.slice(0, i), body.slice(i + 1)];
}

function renderInline(text, key) {
  // **bold** only — the backend writes light markdown.
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((p, i) =>
    p.startsWith('**') && p.endsWith('**') ? (
      <strong key={`${key}-${i}`} className="font-bold text-afi-deep">{p.slice(2, -2)}</strong>
    ) : (
      <React.Fragment key={`${key}-${i}`}>{p}</React.Fragment>
    )
  );
}

export function parseMessage(text) {
  const choices = [];
  const pdfs = [];
  let lastZone = null;
  const lines = String(text || '').split('\n').map((line) => {
    const nodes = [];
    let idx = 0;
    let m;
    TAG.lastIndex = 0;
    while ((m = TAG.exec(line))) {
      if (m.index > idx) nodes.push({ type: 'text', value: line.slice(idx, m.index) });
      const [kind, body] = [m[1], m[2]];
      if (kind === 'ZONE') {
        const [id, label] = splitIdLabel(body);
        lastZone = id;
        nodes.push({ type: 'zone', id, label });
      } else if (kind === 'LOT') {
        // agent.py writes [[LOT:{lot_num}:Lot {lot_num} (…)]] and lot_num may contain ':'
        const m2 = body.match(/^(.*?):(Lot\s.*)$/);
        const [id, label] = m2 ? [m2[1], m2[2]] : splitIdLabel(body);
        nodes.push({ type: 'lot', id, label, zoneId: lastZone });
      } else if (kind === 'CHOIX') choices.push(body);
      else if (kind === 'PDF') {
        const [url, label] = splitUrlLabel(body);
        pdfs.push({ url, label });
      }
      idx = m.index + m[0].length;
    }
    if (idx < line.length) nodes.push({ type: 'text', value: line.slice(idx) });
    return nodes;
  });
  return { lines: lines.filter((n) => n.some((x) => x.type !== 'text' || x.value.trim())), choices, pdfs };
}

export default function MessageContent({ text, onChoice, disabled, onNavigate }) {
  const { t, navigate } = useApp();
  const { lines, choices, pdfs } = parseMessage(text);
  const tableRow = (nodes) => {
    if (!nodes.every((n) => n.type === 'text')) return null;
    const raw = nodes.map((n) => n.value).join('').trim();
    if (!raw.startsWith('|') || !raw.endsWith('|')) return null;
    return raw.slice(1, -1).split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, '|'));
  };
  const tables = new Map();
  const tableLines = new Set();
  for (let i = 0; i + 1 < lines.length; i += 1) {
    const headers = tableRow(lines[i]);
    const separator = tableRow(lines[i + 1]);
    if (!headers || headers.length < 2 || separator?.length !== headers.length
      || !separator.every((cell) => /^:?-{3,}:?$/.test(cell))) continue;
    const rows = [];
    let end = i + 2;
    while (end < lines.length) {
      const row = tableRow(lines[end]);
      if (!row || row.length !== headers.length) break;
      rows.push(row);
      end += 1;
    }
    tables.set(i, { headers, rows });
    for (let j = i + 1; j < end; j += 1) tableLines.add(j);
    i = end - 1;
  }
  const go = (path, params) => {
    onNavigate?.();
    navigate(path, params);
  };

  return (
    <div className="space-y-1.5">
      {lines.map((nodes, li) => {
        if (tableLines.has(li)) return null;
        const table = tables.get(li);
        if (table) return (
          <div key={li} className="max-w-full overflow-x-auto rounded-lg border border-afi-mist">
            <table className="w-full border-collapse text-start text-sm">
              <thead className="bg-afi-ice text-afi-deep">
                <tr>{table.headers.map((cell, ci) => <th key={ci} scope="col" className="px-3 py-2 text-start font-bold">{renderInline(cell, `${li}-head-${ci}`)}</th>)}</tr>
              </thead>
              <tbody>{table.rows.map((row, ri) => (
                <tr key={ri} className="border-t border-afi-mist">
                  {row.map((cell, ci) => <td key={ci} className="px-3 py-2 align-top">{renderInline(cell, `${li}-${ri}-${ci}`)}</td>)}
                </tr>
              ))}</tbody>
            </table>
          </div>
        );
        const first = nodes[0];
        const bullet = first?.type === 'text' && /^\s*[-·•]\s/.test(first.value);
        const indent = first?.type === 'text' && /^\s{2,}/.test(first.value);
        return (
          <p key={li} className={`leading-relaxed ${bullet || indent ? 'ps-3' : ''} ${indent ? 'ms-3' : ''}`}>
            {nodes.map((n, ni) => {
              if (n.type === 'text') {
                const v = ni === 0 ? n.value.replace(/^\s*[-·•]\s/, '• ').replace(/^\s+/, '') : n.value;
                return <React.Fragment key={ni}>{renderInline(v, `${li}-${ni}`)}</React.Fragment>;
              }
              if (n.type === 'zone') {
                return (
                  <button
                    key={ni}
                    type="button"
                    onClick={() => go(paths.zone(n.id))}
                    className="mx-0.5 inline-flex items-center gap-1 rounded-md bg-afi-deep/10 px-1.5 py-0.5 font-semibold text-afi-deep underline decoration-afi-cyan decoration-2 underline-offset-2 hover:bg-afi-deep hover:text-white"
                    title={t('chat.zoneChip')}
                  >
                    <MapPinned size={13} aria-hidden />
                    {n.label}
                  </button>
                );
              }
              return (
                <button
                  key={ni}
                  type="button"
                  onClick={() => (n.zoneId ? go(paths.zone(n.zoneId), { lot: n.id }) : go(paths.search()))}
                  className="mx-0.5 inline-flex items-center gap-1 rounded-md bg-afi-orange/10 px-1.5 py-0.5 text-[13px] font-semibold text-afi-warm hover:bg-afi-orange hover:text-white"
                  title={t('chat.lotChip')}
                >
                  <Square size={11} aria-hidden />
                  {n.label}
                </button>
              );
            })}
          </p>
        );
      })}

      {pdfs.map((p, i) => (
        <a
          key={i}
          href={p.url || undefined}
          target="_blank"
          rel="noreferrer"
          className="mt-2 flex items-center gap-3 rounded-xl border border-afi-mist bg-afi-ice/60 p-2.5 hover:border-afi-cyan"
        >
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-afi-orange text-white">
            <FileText size={18} aria-hidden />
          </span>
          <span className="min-w-0 flex-1 text-sm font-semibold text-afi-deep">{p.label}</span>
          <Download size={16} className="text-afi-teal" aria-label={t('chat.download')} />
        </a>
      ))}

      {choices.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-2" role="group" aria-label={t('chat.suggestions')}>
          {choices.map((c, i) => (
            <button
              key={i}
              type="button"
              disabled={disabled}
              onClick={() => onChoice?.(c)}
              className="rounded-full border-2 border-afi-cyan/60 bg-white px-3 py-1.5 text-sm font-semibold text-afi-deep transition hover:border-afi-cyan hover:bg-afi-cyan hover:text-white disabled:opacity-50"
            >
              {c}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

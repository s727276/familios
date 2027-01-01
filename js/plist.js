// XML property list (plist) builder and parser. No dependencies.
// Supports: dict, array, string, integer, real, true/false, data, date.
// Binary plists are rejected with a clear message (pairing records from
// macOS /var/db/lockdown are XML plists).

import { base64Decode, base64Encode, utf8Decode, utf8Encode } from './bytes.js';

export class PlistError extends Error {}

const XML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' };

function escapeXml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => XML_ESCAPES[ch]);
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value) &&
    !(value instanceof Uint8Array) && !(value instanceof Date) &&
    !(value instanceof ArrayBuffer);
}

function buildValue(value, indent) {
  const pad = '\t'.repeat(indent);
  if (value instanceof Uint8Array) {
    return `${pad}<data>${base64Encode(value)}</data>`;
  }
  if (value instanceof ArrayBuffer) {
    return `${pad}<data>${base64Encode(new Uint8Array(value))}</data>`;
  }
  if (value instanceof Date) {
    return `${pad}<date>${value.toISOString().replace(/\.\d{3}Z$/, 'Z')}</date>`;
  }
  if (value === true) return `${pad}<true/>`;
  if (value === false) return `${pad}<false/>`;
  if (typeof value === 'bigint') {
    return `${pad}<integer>${value.toString()}</integer>`;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new PlistError('Cannot store a non-finite number in a plist.');
    if (Number.isInteger(value)) return `${pad}<integer>${value}</integer>`;
    return `${pad}<real>${value}</real>`;
  }
  if (typeof value === 'string') {
    return `${pad}<string>${escapeXml(value)}</string>`;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return `${pad}<array/>`;
    const items = value.map((item) => buildValue(item, indent + 1)).join('\n');
    return `${pad}<array>\n${items}\n${pad}</array>`;
  }
  if (isPlainObject(value)) {
    const keys = Object.keys(value).filter((k) => value[k] !== undefined && value[k] !== null);
    if (keys.length === 0) return `${pad}<dict/>`;
    const items = keys.map((key) => {
      const child = buildValue(value[key], indent + 1);
      return `${pad}\t<key>${escapeXml(key)}</key>\n${child}`;
    }).join('\n');
    return `${pad}<dict>\n${items}\n${pad}</dict>`;
  }
  throw new PlistError(`Cannot store a value of type ${typeof value} in a plist.`);
}

/** Build an XML plist document from a JS value. Returns bytes (UTF-8). */
export function buildXmlPlist(value) {
  const body = buildValue(value, 0);
  const xml = [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
    '<plist version="1.0">',
    body,
    '</plist>',
    '',
  ].join('\n');
  return utf8Encode(xml);
}

export function buildXmlPlistString(value) {
  return utf8Decode(buildXmlPlist(value));
}

function unescapeXml(text) {
  return text.replace(/&(#x[0-9a-fA-F]+|#\d+|amp|lt|gt|quot|apos);/g, (all, code) => {
    switch (code) {
      case 'amp': return '&';
      case 'lt': return '<';
      case 'gt': return '>';
      case 'quot': return '"';
      case 'apos': return "'";
      default: {
        const num = code[1] === 'x' ? parseInt(code.slice(2), 16) : parseInt(code.slice(1), 10);
        return Number.isFinite(num) ? String.fromCodePoint(num) : all;
      }
    }
  });
}

/** Tokenize an XML plist into tags, text and CDATA pieces. */
function tokenize(xml) {
  const tokens = [];
  let i = 0;
  const n = xml.length;
  while (i < n) {
    const lt = xml.indexOf('<', i);
    if (lt === -1) {
      if (xml.slice(i).trim()) tokens.push({ type: 'text', value: xml.slice(i) });
      break;
    }
    if (lt > i) {
      const text = xml.slice(i, lt);
      if (text.trim()) tokens.push({ type: 'text', value: text });
    }
    if (xml.startsWith('<!--', lt)) {
      const end = xml.indexOf('-->', lt + 4);
      if (end === -1) throw new PlistError('Bad XML: comment is not closed.');
      i = end + 3;
      continue;
    }
    if (xml.startsWith('<![CDATA[', lt)) {
      const end = xml.indexOf(']]>', lt + 9);
      if (end === -1) throw new PlistError('Bad XML: CDATA is not closed.');
      tokens.push({ type: 'text', value: xml.slice(lt + 9, end), cdata: true });
      i = end + 3;
      continue;
    }
    if (xml.startsWith('<?', lt)) {
      const end = xml.indexOf('?>', lt + 2);
      if (end === -1) throw new PlistError('Bad XML: processing instruction is not closed.');
      i = end + 2;
      continue;
    }
    if (xml.startsWith('<!', lt)) {
      const end = xml.indexOf('>', lt + 2);
      if (end === -1) throw new PlistError('Bad XML: declaration is not closed.');
      i = end + 1;
      continue;
    }
    const gt = xml.indexOf('>', lt + 1);
    if (gt === -1) throw new PlistError('Bad XML: tag is not closed.');
    let raw = xml.slice(lt + 1, gt).trim();
    const closing = raw.startsWith('/');
    if (closing) raw = raw.slice(1).trim();
    const selfClosing = !closing && raw.endsWith('/');
    if (selfClosing) raw = raw.slice(0, -1).trim();
    const space = raw.search(/\s/);
    const name = (space === -1 ? raw : raw.slice(0, space)).trim();
    tokens.push({ type: closing ? 'close' : 'open', name, selfClosing });
    i = gt + 1;
  }
  return tokens;
}

/** Parse an XML plist document. Returns JS values: dict -> object, data -> Uint8Array. */
export function parseXmlPlist(input) {
  let xml;
  if (typeof input === 'string') {
    xml = input;
  } else if (input instanceof Uint8Array) {
    xml = utf8Decode(input);
  } else {
    throw new PlistError('Plist input must be a string or bytes.');
  }
  const stripped = xml.replace(/^\uFEFF/, '').trim();
  if (stripped.startsWith('bplist00')) {
    throw new PlistError('This is a binary plist. Open it and save it as an XML plist, or paste the XML text.');
  }
  const tokens = tokenize(stripped);
  let pos = 0;

  function skipText() {
    while (pos < tokens.length && tokens[pos].type === 'text') pos++;
  }

  function readText() {
    const parts = [];
    while (pos < tokens.length && tokens[pos].type === 'text') {
      parts.push(tokens[pos].cdata ? tokens[pos].value : unescapeXml(tokens[pos].value));
      pos++;
    }
    return parts.join('');
  }

  function parseValue() {
    skipText();
    const token = tokens[pos];
    if (!token || token.type !== 'open') {
      throw new PlistError('Bad plist: expected a value.');
    }
    pos++;
    const { name, selfClosing } = token;
    switch (name) {
      case 'dict': {
        const dict = {};
        if (selfClosing) return dict;
        for (;;) {
          skipText();
          const next = tokens[pos];
          if (!next) throw new PlistError('Bad plist: dict is not closed.');
          if (next.type === 'close' && next.name === 'dict') { pos++; return dict; }
          if (next.type !== 'open' || next.name !== 'key') {
            throw new PlistError('Bad plist: expected <key> inside <dict>.');
          }
          pos++;
          const key = next.selfClosing ? '' : readText();
          if (!next.selfClosing) {
            const close = tokens[pos++];
            if (!close || close.type !== 'close' || close.name !== 'key') {
              throw new PlistError('Bad plist: <key> is not closed.');
            }
          }
          dict[key] = parseValue();
        }
      }
      case 'array': {
        const arr = [];
        if (selfClosing) return arr;
        for (;;) {
          skipText();
          const next = tokens[pos];
          if (!next) throw new PlistError('Bad plist: array is not closed.');
          if (next.type === 'close' && next.name === 'array') { pos++; return arr; }
          arr.push(parseValue());
        }
      }
      case 'true':
      case 'false': {
        if (!selfClosing) {
          const close = tokens[pos++];
          if (!close || close.type !== 'close' || close.name !== name) {
            throw new PlistError(`Bad plist: <${name}> is not closed.`);
          }
        }
        return name === 'true';
      }
      case 'string':
      case 'integer':
      case 'real':
      case 'date':
      case 'data': {
        if (selfClosing) {
          if (name === 'string') return '';
          if (name === 'data') return new Uint8Array(0);
          throw new PlistError(`Bad plist: empty <${name}/> is not valid.`);
        }
        const text = readText();
        const close = tokens[pos++];
        if (!close || close.type !== 'close' || close.name !== name) {
          throw new PlistError(`Bad plist: <${name}> is not closed.`);
        }
        if (name === 'string') return text;
        if (name === 'data') return base64Decode(text);
        if (name === 'integer') {
          const num = Number(text.trim());
          if (!Number.isFinite(num)) throw new PlistError(`Bad plist: invalid integer "${text}".`);
          return num;
        }
        if (name === 'real') {
          const num = Number(text.trim());
          if (!Number.isFinite(num)) throw new PlistError(`Bad plist: invalid real "${text}".`);
          return num;
        }
        return new Date(text.trim());
      }
      default:
        throw new PlistError(`Bad plist: unknown element <${name}>.`);
    }
  }

  skipText();
  let value;
  const first = tokens[pos];
  if (first && first.type === 'open' && first.name === 'plist') {
    pos++;
    if (!first.selfClosing) {
      value = parseValue();
      skipText();
      const close = tokens[pos];
      if (!close || close.type !== 'close' || close.name !== 'plist') {
        throw new PlistError('Bad plist: <plist> is not closed.');
      }
    } else {
      throw new PlistError('Bad plist: empty <plist/>.');
    }
  } else {
    value = parseValue();
  }
  return value;
}

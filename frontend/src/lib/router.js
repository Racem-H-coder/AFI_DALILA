// Hash router: canonical paths of the new navigation + redirects for every
// old link (saved conversations, bookmarks, chat chips) so nothing breaks.
//
//   #/                          home
//   #/terrains                  find land (search)
//   (#/terrains/proximite and #/proximity redirect to #/terrains?near=port&dist=30)
//   #/terrains/zone/:code       zone page (?lot=…&group=…)
//   #/avantages                 regional development advantages
//   #/demarches                 AFI procedures
//   #/comparer                  comparison
//   #/admin                     AFI staff area (no public link)
//   #/chat                      full-page chat

const PATTERNS = [
  { name: 'home', re: /^\/$/ },
  { name: 'search', re: /^\/terrains$/ },
  { name: 'zone', re: /^\/terrains\/zone\/([^/]+)$/, keys: ['zone'] },
  { name: 'advantages', re: /^\/avantages$/ },
  { name: 'services', re: /^\/demarches$/ },
  { name: 'compare', re: /^\/comparer$/ },
  { name: 'admin', re: /^\/admin$/ },
  { name: 'chat', re: /^\/chat$/ },
];

/** Top-level section of a route, used by the header to highlight the active entry. */
export const SECTION = {
  search: 'terrains', zone: 'terrains',
  advantages: 'avantages', services: 'demarches', compare: 'comparer',
};

const qs = (params) => {
  const s = new URLSearchParams(Object.entries(params || {}).filter(([, v]) => v !== undefined && v !== null && v !== ''));
  const str = s.toString();
  return str ? `?${str}` : '';
};

export const paths = {
  home: () => '/',
  search: () => '/terrains',
  zone: (code) => `/terrains/zone/${encodeURIComponent(code)}`,
  advantages: () => '/avantages',
  services: () => '/demarches',
  compare: () => '/comparer',
  admin: () => '/admin',
};

/** Old paths → new hash (or null when the path is current). */
function legacy(path, params) {
  switch (path) {
    case '/search':
      return paths.search() + qs(params);
    case '/proximity':
    case '/terrains/proximite':
      // Proximity is a filter of "Trouver un terrain" (same defaults as the old page: port, 30 km).
      return paths.search() + qs({ near: 'port', dist: '30', ...params });
    case '/explorer': {
      const { zone, ...rest } = params;
      return zone ? paths.zone(zone) + qs(rest) : paths.search();
    }
    case '/compare':
      return paths.compare() + qs(params);
    case '/services':
      return paths.services() + qs(params);
    case '/agent':
      return paths.admin();
    default:
      return null;
  }
}

function parse(hash) {
  const h = hash.replace(/^#/, '') || '/';
  const i = h.indexOf('?');
  const path = (i < 0 ? h : h.slice(0, i)) || '/';
  const query = Object.fromEntries(new URLSearchParams(i < 0 ? '' : h.slice(i + 1)));
  return { path, query };
}

/** Reads location.hash, applies legacy redirects (replaceState: no extra history entry). */
export function readRoute() {
  let { path, query } = parse(window.location.hash);
  const target = legacy(path, query);
  if (target) {
    window.history.replaceState(null, '', `#${target}`);
    ({ path, query } = parse(`#${target}`));
  }
  for (const p of PATTERNS) {
    const m = path.match(p.re);
    if (m) {
      const pathParams = {};
      (p.keys || []).forEach((k, idx) => {
        pathParams[k] = decodeURIComponent(m[idx + 1]);
      });
      return { name: p.name, path, params: { ...query, ...pathParams }, section: SECTION[p.name] || p.name };
    }
  }
  return { name: 'home', path: '/', params: {}, section: 'home', notFound: path !== '/' };
}

export function hrefFor(path, params) {
  return `#${path}${qs(params)}`;
}

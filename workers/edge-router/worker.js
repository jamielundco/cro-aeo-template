/**
 * CRO Edge Router - The Central Traffic Cop
 *
 * Handles all incoming requests at the edge:
 *  - Redirect rules from KV (301, 302, canonical)
 *  - A/B split routing with consistent hashing
 *  - AI referral and bot detection
 *  - Traffic classification headers
 *  - Canonical tag injection via HTMLRewriter
 *  - IndexNow key file serving
 *
 * Target: <10ms added latency on all paths.
 */

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const AI_REFERRAL_DOMAINS = [
  'chatgpt.com',
  'copilot.microsoft.com',
  'perplexity.ai',
  'gemini.google.com',
  'claude.ai',
  'you.com',
  'phind.com',
];

// bing.com/chat is a special case -- domain match + path prefix
const BING_CHAT_DOMAIN = 'bing.com';
const BING_CHAT_PATH = '/chat';

const BOT_PATTERNS = [
  'googlebot',
  'bingbot',
  'gptbot',
  'chatgpt-user',
  'claudebot',
  'perplexitybot',
  'yandexbot',
  'baiduspider',
  'duckduckbot',
  'slurp',
  'applebot',
  'facebookexternalhit',
  'twitterbot',
  'rogerbot',
  'linkedinbot',
  'embedly',
  'quora link preview',
  'showyoubot',
  'outbrain',
  'pinterest',
  'semrushbot',
  'ahrefsbot',
  'dotbot',
  'ia_archiver',
  'sogou',
  'exabot',
  'petalbot',
  'bytespider',
  'amazonbot',
  'anthropic-ai',
  'cohere-ai',
  'google-extended',
];

// Precompile a single regex from all bot patterns for fast matching
const BOT_REGEX = new RegExp(BOT_PATTERNS.join('|'), 'i');

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Fast, deterministic 32-bit hash for A/B bucketing.
 * FNV-1a variant -- tiny, no allocations, predictable performance.
 */
function simpleHash(str) {
  let hash = 0x811c9dc5; // FNV offset basis
  for (let i = 0; i < str.length; i++) {
    hash ^= str.charCodeAt(i);
    hash = (hash * 0x01000193) >>> 0; // FNV prime, keep unsigned 32-bit
  }
  return hash;
}

/**
 * Determine if the request referer comes from a known AI chat product.
 */
function isAiReferral(referer) {
  if (!referer) return false;
  try {
    const url = new URL(referer);
    const hostname = url.hostname.toLowerCase();

    // Check bing.com/chat specifically
    if (hostname === BING_CHAT_DOMAIN || hostname.endsWith('.' + BING_CHAT_DOMAIN)) {
      if (url.pathname.startsWith(BING_CHAT_PATH)) return true;
    }

    for (const domain of AI_REFERRAL_DOMAINS) {
      if (hostname === domain || hostname.endsWith('.' + domain)) return true;
    }
  } catch {
    // Malformed referer -- ignore
  }
  return false;
}

/**
 * Detect if the user-agent belongs to a known bot / crawler.
 */
function isBot(ua) {
  if (!ua) return false;
  return BOT_REGEX.test(ua);
}

/**
 * Classify the traffic into a single category.
 * Priority: bot > ai_referral > organic > referral > direct
 */
function classifyTraffic(request) {
  const ua = request.headers.get('user-agent') || '';
  const referer = request.headers.get('referer') || '';

  if (isBot(ua)) return 'bot';
  if (isAiReferral(referer)) return 'ai_referral';

  if (referer) {
    try {
      const refHost = new URL(referer).hostname.toLowerCase();
      // Treat major search engines as organic
      if (
        refHost.includes('google.') ||
        refHost.includes('bing.com') ||
        refHost.includes('yahoo.') ||
        refHost.includes('duckduckgo.com') ||
        refHost.includes('baidu.com') ||
        refHost.includes('yandex.')
      ) {
        return 'organic';
      }
    } catch {
      // Malformed referer
    }
    return 'referral';
  }

  return 'direct';
}

// ---------------------------------------------------------------------------
// URL matching helpers
// ---------------------------------------------------------------------------

/**
 * Normalise a path for comparison: lowercase, strip trailing slash (except root).
 */
function normalisePath(p) {
  let path = p.toLowerCase();
  if (path.length > 1 && path.endsWith('/')) {
    path = path.slice(0, -1);
  }
  return path;
}

/**
 * Match a request path against a rule pattern.
 *  - Exact match (with trailing-slash tolerance)
 *  - Wildcard prefix: "/collections/*" matches "/collections/foo/bar"
 */
function pathMatches(requestPath, pattern) {
  const normReq = normalisePath(requestPath);
  const normPat = normalisePath(pattern);

  // Wildcard match
  if (normPat.endsWith('/*')) {
    const prefix = normPat.slice(0, -2); // remove "/*"
    return normReq === prefix || normReq.startsWith(prefix + '/');
  }

  // Exact match (trailing-slash tolerant because both are normalised)
  return normReq === normPat;
}

/**
 * Check whether a rule's condition applies to the current traffic type.
 */
function conditionMatches(condition, trafficType) {
  if (!condition || condition === 'all') return true;
  if (condition === 'organic') return trafficType === 'organic';
  if (condition === 'ai_referral') return trafficType === 'ai_referral';
  if (condition === 'bot') return trafficType === 'bot';
  return true;
}

// ---------------------------------------------------------------------------
// KV cache layer -- avoid repeated KV reads within a single request
// ---------------------------------------------------------------------------

const kvCache = new Map();

async function kvGet(kv, key) {
  if (kvCache.has(key)) return kvCache.get(key);
  const value = await kv.get(key, { type: 'json' });
  kvCache.set(key, value);
  return value;
}

// ---------------------------------------------------------------------------
// HTMLRewriter handler to inject / replace <link rel="canonical">
// ---------------------------------------------------------------------------

class CanonicalInjector {
  constructor(canonicalUrl) {
    this.canonicalUrl = canonicalUrl;
    this.foundCanonical = false;
  }

  element(element) {
    // If we encounter an existing canonical link, rewrite its href
    if (
      element.tagName === 'link' &&
      (element.getAttribute('rel') || '').toLowerCase() === 'canonical'
    ) {
      element.setAttribute('href', this.canonicalUrl);
      this.foundCanonical = true;
    }

    // When we hit </head>, inject canonical if none was found
    if (element.tagName === 'head' && !this.foundCanonical) {
      element.append(`<link rel="canonical" href="${this.canonicalUrl}" />`, {
        html: true,
      });
    }
  }
}

// ---------------------------------------------------------------------------
// Main handler
// ---------------------------------------------------------------------------

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    // -----------------------------------------------------------------------
    // 1. IndexNow key file -- serve instantly from env var if configured
    // -----------------------------------------------------------------------
    if (env.INDEXNOW_KEY && path === `/${env.INDEXNOW_KEY}.txt`) {
      return new Response(env.INDEXNOW_KEY, {
        headers: { 'content-type': 'text/plain', 'cache-control': 'public, max-age=86400' },
      });
    }

    // -----------------------------------------------------------------------
    // 2. Classify traffic
    // -----------------------------------------------------------------------
    const trafficType = classifyTraffic(request);

    // -----------------------------------------------------------------------
    // 3. Redirect rules from KV
    // -----------------------------------------------------------------------
    const rules = await kvGet(env.CRO_RULES, 'redirect-rules');

    if (Array.isArray(rules)) {
      for (const rule of rules) {
        if (!pathMatches(path, rule.from)) continue;
        if (!conditionMatches(rule.condition, trafficType)) continue;

        // --- Canonical (not a redirect -- inject via HTMLRewriter) ---
        if (rule.type === 'canonical') {
          const originResponse = await fetch(request);
          const contentType = originResponse.headers.get('content-type') || '';
          if (!contentType.includes('text/html')) return originResponse;

          const injector = new CanonicalInjector(rule.to);
          return new HTMLRewriter()
            .on('link[rel="canonical"]', injector)
            .on('head', injector)
            .transform(originResponse);
        }

        // --- 301 / 302 redirects ---
        const statusCode = rule.type === '302' ? 302 : 301;
        let destination = rule.to;

        // Preserve query string on redirects if not already present
        if (url.search && !destination.includes('?')) {
          destination += url.search;
        }

        return Response.redirect(destination, statusCode);
      }
    }

    // -----------------------------------------------------------------------
    // 4. A/B split logic from KV
    // -----------------------------------------------------------------------
    const splits = await kvGet(env.CRO_RULES, 'ab-splits');

    let splitVariant = null;

    if (Array.isArray(splits)) {
      for (const split of splits) {
        if (!split.active) continue;
        if (!pathMatches(path, split.path)) continue;
        if (!conditionMatches(split.condition, trafficType)) continue;

        // Determine bucket from cookie first, then IP, then random
        const cookieName = split.cookie || 'cro_split';
        const cookies = request.headers.get('cookie') || '';
        const cookieMatch = cookies.match(new RegExp(`(?:^|;\\s*)${cookieName}=([^;]+)`));

        let variant;

        if (cookieMatch) {
          variant = cookieMatch[1];
        } else {
          // Build a stable identifier: IP + split id
          const ip = request.headers.get('cf-connecting-ip') || request.headers.get('x-forwarded-for') || '';
          const hashInput = ip + ':' + (split.id || split.path);
          const hashValue = simpleHash(hashInput);

          // Determine bucket from variants weighted allocation
          // split.variants = [{ name: "control", weight: 50 }, { name: "variant_a", weight: 50 }]
          const totalWeight = split.variants.reduce((sum, v) => sum + (v.weight || 0), 0);
          const bucket = hashValue % totalWeight;

          let cumulative = 0;
          for (const v of split.variants) {
            cumulative += v.weight || 0;
            if (bucket < cumulative) {
              variant = v.name;
              break;
            }
          }

          if (!variant) variant = split.variants[0]?.name || 'control';
        }

        splitVariant = variant;
        break; // first matching split wins
      }
    }

    // -----------------------------------------------------------------------
    // 5. Fetch origin response
    // -----------------------------------------------------------------------
    const modifiedRequest = new Request(request);
    // Attach classification headers for downstream workers / origin
    modifiedRequest.headers.set('X-CRO-Traffic', trafficType);
    if (splitVariant) {
      modifiedRequest.headers.set('X-CRO-Split', splitVariant);
    }

    const response = await fetch(modifiedRequest);

    // -----------------------------------------------------------------------
    // 6. Attach response headers
    // -----------------------------------------------------------------------
    const newResponse = new Response(response.body, response);
    newResponse.headers.set('X-CRO-Traffic', trafficType);

    if (splitVariant) {
      newResponse.headers.set('X-CRO-Split', splitVariant);

      // Set cookie if not already present
      const cookies = request.headers.get('cookie') || '';
      const activeSplit = splits?.find((s) => s.active && pathMatches(path, s.path));
      const cookieName = activeSplit?.cookie || 'cro_split';

      if (!cookies.includes(`${cookieName}=`)) {
        const maxAge = activeSplit?.cookie_ttl || 86400 * 30; // default 30 days
        newResponse.headers.append(
          'Set-Cookie',
          `${cookieName}=${splitVariant}; Path=/; Max-Age=${maxAge}; SameSite=Lax; Secure`
        );
      }
    }

    // -----------------------------------------------------------------------
    // 7. Route-level canonical injection (from split config)
    // -----------------------------------------------------------------------
    if (splitVariant) {
      const activeSplit = splits?.find((s) => s.active && pathMatches(path, s.path));
      const activeVariant = activeSplit?.variants?.find((v) => v.name === splitVariant);

      if (activeVariant?.canonical) {
        const contentType = newResponse.headers.get('content-type') || '';
        if (contentType.includes('text/html')) {
          const injector = new CanonicalInjector(activeVariant.canonical);
          return new HTMLRewriter()
            .on('link[rel="canonical"]', injector)
            .on('head', injector)
            .transform(newResponse);
        }
      }
    }

    return newResponse;
  },
};

/**
 * CRO Traffic Logger
 *
 * Captures request-level telemetry asynchronously via waitUntil.
 * Writes to hourly-batched KV keys with a 30-day TTL.
 * Never blocks the origin response.
 *
 * Logged fields:
 *   timestamp, path, query_string, referer, user_agent, country,
 *   device, traffic_type, cro_route, cro_split, status_code
 */

// ---------------------------------------------------------------------------
// Constants -- mirrored from edge-router for consistency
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

const BOT_REGEX = new RegExp(BOT_PATTERNS.join('|'), 'i');

// 30 days in seconds
const TTL_SECONDS = 30 * 24 * 60 * 60;

// Maximum entries per hourly batch before rotating to a new sub-key.
// Keeps individual KV values well under the 25 MiB limit.
const MAX_BATCH_SIZE = 5000;

// ---------------------------------------------------------------------------
// Traffic classification helpers (same logic as edge-router)
// ---------------------------------------------------------------------------

function isAiReferral(referer) {
  if (!referer) return false;
  try {
    const url = new URL(referer);
    const hostname = url.hostname.toLowerCase();

    if (hostname === BING_CHAT_DOMAIN || hostname.endsWith('.' + BING_CHAT_DOMAIN)) {
      if (url.pathname.startsWith(BING_CHAT_PATH)) return true;
    }

    for (const domain of AI_REFERRAL_DOMAINS) {
      if (hostname === domain || hostname.endsWith('.' + domain)) return true;
    }
  } catch {
    // Malformed referer
  }
  return false;
}

function isBot(ua) {
  if (!ua) return false;
  return BOT_REGEX.test(ua);
}

function classifyTraffic(request) {
  const ua = request.headers.get('user-agent') || '';
  const referer = request.headers.get('referer') || '';

  if (isBot(ua)) return 'bot';
  if (isAiReferral(referer)) return 'ai_referral';

  if (referer) {
    try {
      const refHost = new URL(referer).hostname.toLowerCase();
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
// Device detection
// ---------------------------------------------------------------------------

/**
 * Simple device detection from User-Agent.
 * Returns "mobile", "tablet", or "desktop".
 */
function detectDevice(ua) {
  if (!ua) return 'desktop';
  const lower = ua.toLowerCase();

  // Check tablet first (iPad, Android tablet, etc.)
  if (
    lower.includes('ipad') ||
    lower.includes('tablet') ||
    (lower.includes('android') && !lower.includes('mobile')) ||
    lower.includes('kindle') ||
    lower.includes('silk')
  ) {
    return 'tablet';
  }

  // Mobile
  if (
    lower.includes('mobile') ||
    lower.includes('iphone') ||
    lower.includes('ipod') ||
    lower.includes('android') ||
    lower.includes('opera mini') ||
    lower.includes('opera mobi') ||
    lower.includes('windows phone') ||
    lower.includes('blackberry') ||
    lower.includes('bb10')
  ) {
    return 'mobile';
  }

  return 'desktop';
}

// ---------------------------------------------------------------------------
// Hourly batch key generation
// ---------------------------------------------------------------------------

/**
 * Returns a KV key like "traffic:2026-02-17T14" for the current hour (UTC).
 */
function hourlyKey(now) {
  const iso = now.toISOString(); // "2026-02-17T14:23:01.123Z"
  const hourPart = iso.slice(0, 13); // "2026-02-17T14"
  return `traffic:${hourPart}`;
}

// ---------------------------------------------------------------------------
// Log writing
// ---------------------------------------------------------------------------

/**
 * Append a log entry to the current hourly batch in KV.
 * Uses optimistic read-modify-write. If the batch is full, appends a
 * sub-key suffix to start a new batch for the same hour.
 */
async function writeLog(kv, entry) {
  const now = new Date(entry.timestamp);
  const baseKey = hourlyKey(now);

  // Try to read existing batch
  let key = baseKey;
  let batch = await kv.get(key, { type: 'json' });

  if (batch && batch.length >= MAX_BATCH_SIZE) {
    // Find next available sub-key
    let suffix = 1;
    while (true) {
      key = `${baseKey}:${suffix}`;
      const existing = await kv.get(key, { type: 'json' });
      if (!existing || existing.length < MAX_BATCH_SIZE) {
        batch = existing;
        break;
      }
      suffix++;
    }
  }

  if (!batch) batch = [];
  batch.push(entry);

  await kv.put(key, JSON.stringify(batch), {
    expirationTtl: TTL_SECONDS,
  });
}

// ---------------------------------------------------------------------------
// Main handler
// ---------------------------------------------------------------------------

export default {
  async fetch(request, env, ctx) {
    // Immediately pass through to origin -- never block
    const response = await fetch(request);

    // Asynchronously log the request data
    ctx.waitUntil(
      (async () => {
        try {
          const url = new URL(request.url);
          const ua = request.headers.get('user-agent') || '';
          const referer = request.headers.get('referer') || '';

          // Prefer the header set by edge-router, fall back to local classification
          const trafficType =
            request.headers.get('x-cro-traffic') || classifyTraffic(request);

          const entry = {
            timestamp: new Date().toISOString(),
            path: url.pathname,
            query_string: url.search || '',
            referer: referer,
            user_agent: ua,
            country: request.headers.get('cf-ipcountry') || '',
            device: detectDevice(ua),
            traffic_type: trafficType,
            cro_route: request.headers.get('x-cro-route') || '',
            cro_split: request.headers.get('x-cro-split') || '',
            status_code: response.status,
          };

          await writeLog(env.CRO_TRAFFIC_LOG, entry);
        } catch (err) {
          // Logging must never throw or affect the response.
          // In production, consider sending to a dead-letter queue.
          console.error('Traffic logger error:', err);
        }
      })()
    );

    return response;
  },
};

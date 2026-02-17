/**
 * CRO Variant Server (OPTIONAL)
 *
 * Edge-side CRO modifications powered by HTMLRewriter.
 * Reads variant configurations from KV and applies DOM mutations
 * at the edge before the response reaches the browser.
 *
 * Supported modification types:
 *   - replace_text    : Replace the text content of matched elements
 *   - replace_attribute : Set or change an attribute on matched elements
 *   - prepend         : Insert HTML before the first child of matched elements
 *   - append          : Insert HTML after the last child of matched elements
 *   - remove          : Remove matched elements entirely
 *
 * Variant configs are stored in KV under "variants" key as a JSON array.
 * Each variant can specify an active flag and optional start_date / end_date.
 * If no active variant matches the current request, the response passes through.
 */

// ---------------------------------------------------------------------------
// Helpers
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
 * Match a request path against a pattern.
 *  - Exact match (trailing-slash tolerant)
 *  - Wildcard prefix: "/collections/*"
 */
function pathMatches(requestPath, pattern) {
  const normReq = normalisePath(requestPath);
  const normPat = normalisePath(pattern);

  if (normPat.endsWith('/*')) {
    const prefix = normPat.slice(0, -2);
    return normReq === prefix || normReq.startsWith(prefix + '/');
  }

  return normReq === normPat;
}

/**
 * Check whether a variant is currently active based on its config.
 * Returns true if:
 *   - variant.active is true (or not explicitly false)
 *   - Current time is within [start_date, end_date] if specified
 */
function isVariantActive(variant) {
  if (variant.active === false) return false;

  const now = Date.now();

  if (variant.start_date) {
    const start = new Date(variant.start_date).getTime();
    if (isNaN(start) || now < start) return false;
  }

  if (variant.end_date) {
    const end = new Date(variant.end_date).getTime();
    if (isNaN(end) || now > end) return false;
  }

  return true;
}

// ---------------------------------------------------------------------------
// HTMLRewriter element handlers for each modification type
// ---------------------------------------------------------------------------

/**
 * Replace the text content of matched elements.
 *
 * Config: { selector, type: "replace_text", value: "New text content" }
 */
class ReplaceTextHandler {
  constructor(value) {
    this.value = value;
    this.replaced = false;
  }

  text(textChunk) {
    if (!this.replaced) {
      textChunk.replace(this.value);
      this.replaced = true;
    } else {
      textChunk.remove();
    }
  }
}

/**
 * Replace or set an attribute on matched elements.
 *
 * Config: { selector, type: "replace_attribute", attribute: "href", value: "/new-link" }
 */
class ReplaceAttributeHandler {
  constructor(attribute, value) {
    this.attribute = attribute;
    this.value = value;
  }

  element(element) {
    element.setAttribute(this.attribute, this.value);
  }
}

/**
 * Prepend HTML content before the first child of matched elements.
 *
 * Config: { selector, type: "prepend", value: "<div class='banner'>Sale!</div>" }
 */
class PrependHandler {
  constructor(value) {
    this.value = value;
  }

  element(element) {
    element.prepend(this.value, { html: true });
  }
}

/**
 * Append HTML content after the last child of matched elements.
 *
 * Config: { selector, type: "append", value: "<p>Added at the bottom</p>" }
 */
class AppendHandler {
  constructor(value) {
    this.value = value;
  }

  element(element) {
    element.append(this.value, { html: true });
  }
}

/**
 * Remove matched elements entirely.
 *
 * Config: { selector, type: "remove" }
 */
class RemoveHandler {
  element(element) {
    element.remove();
  }
}

// ---------------------------------------------------------------------------
// Build HTMLRewriter from variant modifications
// ---------------------------------------------------------------------------

/**
 * Given a list of modifications, attach the appropriate handlers to an
 * HTMLRewriter instance and return it.
 *
 * Each modification object:
 * {
 *   selector: "h1.product-title",
 *   type: "replace_text" | "replace_attribute" | "prepend" | "append" | "remove",
 *   attribute?: "href",   // only for replace_attribute
 *   value?: "..."         // the new content / attribute value
 * }
 */
function buildRewriter(modifications) {
  let rewriter = new HTMLRewriter();

  for (const mod of modifications) {
    if (!mod.selector || !mod.type) continue;

    switch (mod.type) {
      case 'replace_text':
        rewriter = rewriter.on(mod.selector, new ReplaceTextHandler(mod.value || ''));
        break;

      case 'replace_attribute':
        if (mod.attribute) {
          rewriter = rewriter.on(
            mod.selector,
            new ReplaceAttributeHandler(mod.attribute, mod.value || '')
          );
        }
        break;

      case 'prepend':
        rewriter = rewriter.on(mod.selector, new PrependHandler(mod.value || ''));
        break;

      case 'append':
        rewriter = rewriter.on(mod.selector, new AppendHandler(mod.value || ''));
        break;

      case 'remove':
        rewriter = rewriter.on(mod.selector, new RemoveHandler());
        break;

      default:
        // Unknown modification type -- skip
        break;
    }
  }

  return rewriter;
}

// ---------------------------------------------------------------------------
// Main handler
// ---------------------------------------------------------------------------

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    // Fetch the origin response immediately
    const response = await fetch(request);

    // Only process HTML responses
    const contentType = response.headers.get('content-type') || '';
    if (!contentType.includes('text/html')) {
      return response;
    }

    // Load variant configs from KV
    let variants;
    try {
      variants = await env.CRO_VARIANTS.get('variants', { type: 'json' });
    } catch {
      // KV read failure -- pass through
      return response;
    }

    if (!Array.isArray(variants) || variants.length === 0) {
      return response;
    }

    // Determine which split variant this request belongs to (set by edge-router)
    const splitVariant = request.headers.get('x-cro-split') || '';

    // Find the first matching, active variant
    let matchedVariant = null;

    for (const variant of variants) {
      // Must be active and within date range
      if (!isVariantActive(variant)) continue;

      // Path must match
      if (variant.path && !pathMatches(path, variant.path)) continue;

      // If the variant is tied to a specific split, check it
      if (variant.split && variant.split !== splitVariant) continue;

      matchedVariant = variant;
      break;
    }

    if (!matchedVariant || !Array.isArray(matchedVariant.modifications) || matchedVariant.modifications.length === 0) {
      return response;
    }

    // Build and apply the HTMLRewriter
    const rewriter = buildRewriter(matchedVariant.modifications);

    // Set a header so downstream systems know a variant was applied
    const transformedResponse = new Response(response.body, response);
    transformedResponse.headers.set('X-CRO-Variant', matchedVariant.id || matchedVariant.name || 'active');

    return rewriter.transform(transformedResponse);
  },
};

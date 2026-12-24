/**
 * Pure parser for decoding @rlnarayanan-style X stock posts into structured trade cards.
 * No network or browser dependencies.
 */

const SYMBOL_ALIASES = [
  { regex: /\breliance\b/i, symbol: "RELIANCE" },
  { regex: /\bhcl\s*tech\b/i, symbol: "HCLTECH" },
  { regex: /\badani\s*power\b/i, symbol: "ADANIPOWER" },
  { regex: /\badani\s*ports\b/i, symbol: "ADANIPORTS" },
  { regex: /\btata\s*steel\b/i, symbol: "TATASTEEL" },
  { regex: /\bpvr\s*inox\b/i, symbol: "PVRINOX" },
  { regex: /\bzydus(?:\s*life|\s*lifesciences)?\b/i, symbol: "ZYDUSLIFE" },
  { regex: /\bcipla\b/i, symbol: "CIPLA" },
  { regex: /\bbank\s*of\s*maharashtra\b/i, symbol: "MAHABANK" },
  { regex: /\bbank\s*(?:of\s*)?baroda\b/i, symbol: "BANKBARODA" },
  { regex: /\bbank\s*of\s*india\b/i, symbol: "BANKINDIA" },
  { regex: /\bhdfc\s*bank\b/i, symbol: "HDFCBANK" },
  { regex: /\bitc\s*hotels\b/i, symbol: "ITCHOTELS" },
  { regex: /\bitc\b/i, symbol: "ITC" },
  { regex: /\bmarico\b/i, symbol: "MARICO" },
  { regex: /\balembic\b/i, symbol: "ALEMBICLTD" },
  { regex: /\bhindustan\s*copper\b/i, symbol: "HINDCOPPER" },
  { regex: /\bkpr\s*mill\b/i, symbol: "KPRMILL" },
  { regex: /\bintel\b/i, symbol: "INTC" },
  { regex: /\bmicron\b/i, symbol: "MU" },
  { regex: /\bmrna\b|\bmoderna\b/i, symbol: "MRNA" },
  { regex: /\b(?:bitcoin|botcoin)\b/i, symbol: "BTC" },
  { regex: /\bgold\b/i, symbol: "GOLD" },
  { regex: /\bsilver\b/i, symbol: "SILVER" },
];

const IGNORE_HASHTAGS = new Set([
  "WEALTHBUILDING",
  "WEALTH",
  "PROJECTPROSPERITY2047",
  "PROJECTWEALTH",
  "NIFTYETF",
  "BANKNIFTY",
  "FMCG",
  "TRADEDEAL",
  "STOCK",
  "STOCKS",
  "MARKET",
  "MARKETS",
  "INVESTING",
  "COMPOUNDING",
]);

function toNumber(str) {
  if (!str) return null;
  const cleaned = String(str).replace(/,/g, "").trim();
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : null;
}

function parsePriceOrRange(text, pattern) {
  const m = text.match(pattern);
  if (!m) return null;
  const low = toNumber(m[1]);
  const highRaw = m[2] ? m[2].trim() : null;
  let high = toNumber(highRaw);

  // Handle shorthand like "1240-45" -> 1240 to 1245
  if (low !== null && high !== null && high < low && highRaw && highRaw.length <= 2) {
    const prefix = Math.floor(low / 100) * 100;
    const expanded = prefix + high;
    if (expanded >= low) high = expanded;
  }

  if (low === null) return null;
  if (high !== null && high >= low) {
    return { low, high, mid: Number(((low + high) / 2).toFixed(2)) };
  }
  return { low, high: low, mid: low };
}

export function extractSymbols(text) {
  const found = new Set();

  for (const { regex, symbol } of SYMBOL_ALIASES) {
    if (regex.test(text)) {
      found.add(symbol);
    }
  }

  const hashtagMatches = text.matchAll(/#([A-Za-z][A-Za-z0-9_]{1,20})/g);
  for (const m of hashtagMatches) {
    const tag = m[1].toUpperCase();
    if (!IGNORE_HASHTAGS.has(tag)) {
      if (tag === "ZYDUS" || tag === "ZYDUSLIFE") found.add("ZYDUSLIFE");
      else if (tag === "BOTCOIN") found.add("BTC");
      else if (tag === "BANKBARODA") found.add("BANKBARODA");
      else if (tag === "BANKOFINDIA") found.add("BANKINDIA");
      else if (tag === "HDFC") found.add("HDFCBANK");
      else found.add(tag);
    }
  }

  return Array.from(found);
}

export function detectAction(text) {
  if (/\bbook\s+profits?\b/i.test(text)) return "BOOK_PROFIT";
  if (/\bshort\b/i.test(text)) return "SHORT";
  if (/\bexit\b/i.test(text)) return "EXIT";
  if (/\bbuy\b.*\bagain\b|\bre-?entry\b/i.test(text)) return "RE_BUY";
  if (/\baccumulate\b/i.test(text)) return "ACCUMULATE";
  if (/\bbuy\b|\bpicked\s+up\b/i.test(text)) return "BUY";
  if (/\b(?:already\s+long|long\s+from|still\s+holding|holding\s+from|wait\s+for\s+the\s+target)\b/i.test(text)) {
    return "HOLD_LONG";
  }
  return "MENTION";
}

export function classifyArchetype(text, horizonMonthsMid) {
  const tags = [];
  if (/investmentz@gmail\.com|projectprosperity|projectwealth/i.test(text)) {
    tags.push("promo_funnel");
  }
  if (/book\s+value|market\s+cap|listed\s+investments|land\s+value|sotp|unlocking/i.test(text)) {
    tags.push("deep_value_sotp");
  }
  if (/tariff|fta|eu\s+revenue|electricity|after\s+sunset|policy|macro|deficit/i.test(text)) {
    tags.push("policy_macro_arbitrage");
  }
  if (/bank\s+and\s+banks|banknifty|maharashtra|baroda|hdfcbank/i.test(text)) {
    tags.push("banking_thesis");
  }
  if (/\$|intel|micron|moderna|mrna|gold|silver|bitcoin|botcoin/i.test(text)) {
    tags.push("us_commodity_crypto");
  }
  if (horizonMonthsMid !== null && horizonMonthsMid <= 10) {
    tags.push("tactical_swing");
  } else if (horizonMonthsMid !== null && horizonMonthsMid >= 18) {
    tags.push("structural_compounder");
  }
  return tags.length ? tags : ["general_commentary"];
}

export function parseHorizon(text) {
  const m = text.match(/(\d+)\s*(?:[-–to]+\s*(\d+))?\s*months?/i);
  if (!m) return null;
  const minMonths = Number(m[1]);
  const maxMonths = m[2] ? Number(m[2]) : minMonths;
  return {
    raw: m[0],
    min_months: minMonths,
    max_months: maxMonths,
    mid_months: (minMonths + maxMonths) / 2,
  };
}

export function parseStopLoss(text) {
  const patterns = [
    /(?:₹|\$)?\s*([\d,]+(?:\.\d+)?)\s+is\s+(closing|weekly\s+close|daily\s+close)?\s*stop/i,
    /stop(?:\s+loss)?\s+(?:at\s+)?(?:₹|\$)?\s*([\d,]+(?:\.\d+)?)(?:\s+on\s+a\s+(weekly\s+close|daily\s+close|closing))?/i,
  ];

  for (const p of patterns) {
    const m = text.match(p);
    if (m) {
      const price = toNumber(m[1]);
      if (price !== null) {
        return {
          price,
          type: (m[2] || "unspecified").toLowerCase().trim(),
        };
      }
    }
  }
  return null;
}

export function parseTarget(text) {
  // Check absolute price target first: "target of ₹386", "target of ₹120-130", "target of $42000"
  const absMatch = parsePriceOrRange(
    text,
    /target(?:\s+of)?\s+(?:₹|\$)?\s*([\d,]+(?:\.\d+)?)(?:\s*[-–]\s*([\d,]+(?:\.\d+)?))?/i
  );
  if (absMatch) {
    return { kind: "price", ...absMatch };
  }

  // Check % upside target: "20% plus", "22-29% upside", "13-18% upside"
  const pctMatch = text.match(/(\d+(?:\.\d+)?)\s*(?:[-–]\s*(\d+(?:\.\d+)?))?\s*%\s*(?:plus|upside|\+)/i);
  if (pctMatch) {
    const lowPct = Number(pctMatch[1]);
    const highPct = pctMatch[2] ? Number(pctMatch[2]) : lowPct;
    return {
      kind: "percent",
      low_pct: lowPct,
      high_pct: highPct,
      mid_pct: Number(((lowPct + highPct) / 2).toFixed(2)),
    };
  }

  return null;
}

export function parseEntry(text) {
  const patterns = [
    /(?:cmp|buying\s+range|buy\s+(?:[a-z\s]+?\s+)?at|long\s+from|average(?:\s+cost)?(?:\s+of\s+sip)?\s+is|bought\s+at(?:\s+an\s+average\s+of)?)\s*[-:]?\s*(?:₹|\$)?\s*([\d,]+(?:\.\d+)?)(?:\s*[-–]\s*(?:₹|\$)?\s*([\d,]+(?:\.\d+)?))?/i,
    /picked\s+up\s+#?[a-z]+\s+at\s*(?:₹|\$)?\s*([\d,]+(?:\.\d+)?)/i,
  ];

  for (const p of patterns) {
    const res = parsePriceOrRange(text, p);
    if (res) return res;
  }
  return null;
}

export function parsePost(post) {
  const text = typeof post === "string" ? post : String(post?.text || "");
  const symbols = extractSymbols(text);
  const action = detectAction(text);
  const entry = parseEntry(text);
  const stop_loss = parseStopLoss(text);
  const target = parseTarget(text);
  const horizon = parseHorizon(text);
  const archetypes = classifyArchetype(text, horizon ? horizon.mid_months : null);

  let risk_reward = null;
  if (entry && stop_loss && target && entry.mid > stop_loss.price) {
    const riskPct = ((entry.mid - stop_loss.price) / entry.mid) * 100;
    let rewardPct = null;
    if (target.kind === "price" && target.mid > entry.mid) {
      rewardPct = ((target.mid - entry.mid) / entry.mid) * 100;
    } else if (target.kind === "percent") {
      rewardPct = target.mid_pct;
    }
    if (riskPct > 0 && rewardPct !== null) {
      risk_reward = {
        risk_pct: Number(riskPct.toFixed(2)),
        reward_pct: Number(rewardPct.toFixed(2)),
        ratio: Number((rewardPct / riskPct).toFixed(2)),
      };
    }
  }

  return {
    id: post?.id || null,
    url: post?.url || null,
    datetime: post?.datetime || null,
    action,
    symbols,
    entry,
    stop_loss,
    target,
    horizon,
    risk_reward,
    archetypes,
    has_promo_funnel: archetypes.includes("promo_funnel"),
    raw_text: text,
  };
}

export function parseStockCalls(posts) {
  const list = Array.isArray(posts) ? posts : [];
  const cards = list.map(parsePost);
  const actionable = cards.filter(
    (c) => c.symbols.length > 0 && c.action !== "MENTION"
  );
  const promoFlags = cards.filter((c) => c.has_promo_funnel).length;

  return {
    total_posts: cards.length,
    actionable_calls: actionable.length,
    promo_flagged_posts: promoFlags,
    calls: cards,
  };
}

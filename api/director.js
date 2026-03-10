import { GoogleGenerativeAI } from '@google/generative-ai';

const MODEL_NAME = 'gemini-1.5-flash';
const REQUEST_TYPES = new Set(['CRISIS', 'MAP', 'DEATH_LOG']);
const SEVERITIES = ['Minor', 'Serious', 'Critical', 'Cascading'];
const MAP_NODE_TYPES = ['hazard', 'supply', 'anomaly', 'boss'];
const MAP_RISKS = ['low', 'medium', 'high'];
const CRISIS_TYPE_IDS = [
  'navigation_failure',
  'comms_blackout',
  'reactor_overload',
  'coolant_leak',
  'infection_outbreak',
  'crew_breakdown',
  'containment_breach',
  'oxygen_failure',
  'pressure_rupture',
  'signal_jamming',
  'coordinated_refusal',
  'command_lockout_attempt',
  'mutiny_endgame',
  'identity_breach_detected',
  'quarantine_verification',
  'impostor_sabotage'
];

function safeJson(res, status, payload) {
  res.status(status).json(payload);
}

function parseBody(body) {
  if (!body) return null;
  if (typeof body === 'object') return body;
  if (typeof body === 'string') {
    try {
      return JSON.parse(body);
    } catch {
      return null;
    }
  }
  return null;
}

function clamp(n, min, max) {
  return Math.max(min, Math.min(max, n));
}

function normalizeGameState(input = {}) {
  const tracksIn = input.tracks || {};
  return {
    stage: clamp(Number(input.stage || 1), 1, 99),
    hull: clamp(Number(input.hull || 100), 0, 100),
    power: clamp(Number(input.power || 100), 0, 100),
    oxygen: clamp(Number(input.oxygen || 100), 0, 100),
    tracks: {
      trust: clamp(Number(tracksIn.trust ?? 5), 0, 10),
      drill: clamp(Number(tracksIn.drill ?? 5), 0, 10),
      signal: clamp(Number(tracksIn.signal ?? 5), 0, 10)
    },
    deadCrew: Array.isArray(input.deadCrew)
      ? input.deadCrew.map(v => String(v)).slice(0, 8)
      : [],
    history: Array.isArray(input.history)
      ? input.history.map(v => String(v)).slice(0, 30)
      : []
  };
}

function extractJsonBlock(rawText) {
  if (!rawText || typeof rawText !== 'string') return null;
  const trimmed = rawText.trim();
  try {
    return JSON.parse(trimmed);
  } catch {
    // try fenced block first
    const fence = trimmed.match(/```json\s*([\s\S]*?)```/i);
    if (fence && fence[1]) {
      try {
        return JSON.parse(fence[1].trim());
      } catch {
        // continue to object/array extraction
      }
    }

    const firstObj = trimmed.indexOf('{');
    const lastObj = trimmed.lastIndexOf('}');
    if (firstObj !== -1 && lastObj > firstObj) {
      try {
        return JSON.parse(trimmed.slice(firstObj, lastObj + 1));
      } catch {
        // continue
      }
    }

    const firstArr = trimmed.indexOf('[');
    const lastArr = trimmed.lastIndexOf(']');
    if (firstArr !== -1 && lastArr > firstArr) {
      try {
        return JSON.parse(trimmed.slice(firstArr, lastArr + 1));
      } catch {
        return null;
      }
    }
    return null;
  }
}

function withTimeout(promise, ms) {
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      setTimeout(() => reject(new Error(`DIRECTOR_TIMEOUT_${ms}MS`)), ms);
    })
  ]);
}

function normalizeNode(node, idx) {
  if (!node || typeof node !== 'object') return null;
  const type = MAP_NODE_TYPES.includes(String(node.type || '').toLowerCase())
    ? String(node.type).toLowerCase()
    : 'hazard';
  const risk = MAP_RISKS.includes(String(node.risk || '').toLowerCase())
    ? String(node.risk).toLowerCase()
    : 'medium';

  return {
    id: String(node.id || `node_${idx + 1}`),
    name: String(node.name || `Sector ${idx + 1}`),
    type,
    risk
  };
}

function pickOne(list) {
  return list[Math.floor(Math.random() * list.length)];
}

function fallbackMapNodes(gameState) {
  const nodes = [];
  const hullCritical = gameState.hull < 30;
  const allowBoss = gameState.stage > 3;

  const hazardPool = [
    { name: 'Thermal Vents', type: 'hazard', risk: 'high' },
    { name: 'Faulted Bulkhead', type: 'hazard', risk: 'medium' },
    { name: 'Pressure Faultline', type: 'hazard', risk: 'high' }
  ];
  const supplyPool = [
    { name: 'Emergency Cache', type: 'supply', risk: 'low' },
    { name: 'Abandoned Drone Bay', type: 'supply', risk: 'medium' },
    { name: 'Life Support Depot', type: 'supply', risk: 'low' }
  ];
  const anomalyPool = [
    { name: 'Signal Bloom', type: 'anomaly', risk: 'medium' },
    { name: 'Fractured Relay', type: 'anomaly', risk: 'high' },
    { name: 'Echo Corridor', type: 'anomaly', risk: 'medium' }
  ];
  const bossPool = [
    { name: 'The Leviathan', type: 'boss', risk: 'high' },
    { name: 'Channel Zero Core', type: 'boss', risk: 'high' }
  ];

  if (hullCritical) {
    nodes.push({ ...pickOne(supplyPool), id: 'node_1' });
  } else {
    nodes.push({ ...pickOne(hazardPool), id: 'node_1' });
  }
  nodes.push({ ...pickOne(anomalyPool), id: 'node_2' });
  if (allowBoss && Math.random() < 0.6) {
    nodes.push({ ...pickOne(bossPool), id: 'node_3' });
  } else {
    const lastPool = hullCritical ? supplyPool : hazardPool;
    nodes.push({ ...pickOne(lastPool), id: 'node_3' });
  }

  return nodes;
}

function normalizeMapResponse(raw, gameState) {
  const rawNodes = Array.isArray(raw)
    ? raw
    : (raw && Array.isArray(raw.nodes) ? raw.nodes : []);
  const normalized = rawNodes.map((n, idx) => normalizeNode(n, idx)).filter(Boolean).slice(0, 3);
  const fallback = fallbackMapNodes(gameState);
  while (normalized.length < 3) {
    const idx = normalized.length;
    normalized.push({ ...fallback[idx], id: `node_${idx + 1}` });
  }

  // Bias enforcement
  if (gameState.hull < 30 && !normalized.some(n => n.type === 'supply')) {
    normalized[2] = { ...pickOne(fallbackMapNodes({ ...gameState, hull: 10 }).filter(n => n.type === 'supply')), id: normalized[2].id };
  }
  if (gameState.stage > 3 && !normalized.some(n => n.type === 'boss') && Math.random() < 0.45) {
    normalized[1] = { id: normalized[1].id, name: 'The Leviathan', type: 'boss', risk: 'high' };
  }
  return normalized;
}

function fallbackDirectedCrisis(gameState, node) {
  const nodeType = node && node.type ? String(node.type).toLowerCase() : 'hazard';
  const minResource = Math.min(gameState.hull, gameState.power, gameState.oxygen);
  const highResources = minResource >= 65;
  const desperate = minResource < 30;

  let typeOptions = ['navigation_failure', 'comms_blackout', 'coolant_leak', 'oxygen_failure'];
  if (nodeType === 'hazard') typeOptions = ['pressure_rupture', 'reactor_overload', 'coolant_leak'];
  if (nodeType === 'anomaly') typeOptions = ['signal_jamming', 'comms_blackout', 'identity_breach_detected'];
  if (nodeType === 'supply') typeOptions = ['oxygen_failure', 'navigation_failure', 'crew_breakdown'];
  if (nodeType === 'boss') typeOptions = ['pressure_rupture', 'reactor_overload', 'command_lockout_attempt'];

  const typeId = pickOne(typeOptions);
  const severity = desperate
    ? pickOne(['Serious', 'Critical'])
    : (highResources ? pickOne(['Critical', 'Cascading']) : pickOne(['Minor', 'Serious', 'Critical']));
  const riskProfile = desperate ? 'desperate_bargain' : (highResources ? 'high_risk_high_reward' : 'balanced');

  const opener = desperate
    ? `Desperate bargain: ${node && node.name ? node.name : 'route'} can stabilize one system while stressing another.`
    : `Director route lock: ${node && node.name ? node.name : 'selected node'} is triggering a ${severity.toLowerCase()} incident profile.`;
  const success = desperate
    ? 'You bought time through a costly compromise. The crew survives another cycle.'
    : 'The high-risk command paid off. Systems recovered faster than expected.';
  const failure = desperate
    ? 'The bargain collapsed. Reserve margins were exhausted and systems cascaded.'
    : 'The gamble broke containment. Damage spreads across adjacent sectors.';

  return { typeId, severity, opener, success, failure, riskProfile };
}

function normalizeCrisisPayload(raw, gameState, node) {
  const fallback = fallbackDirectedCrisis(gameState, node);
  if (!raw || typeof raw !== 'object') {
    return fallback;
  }
  const typeId = CRISIS_TYPE_IDS.includes(String(raw.typeId))
    ? String(raw.typeId)
    : fallback.typeId;
  const severity = SEVERITIES.includes(String(raw.severity))
    ? String(raw.severity)
    : fallback.severity;
  const opener = String(raw.opener || '').trim() || fallback.opener;
  const success = String(raw.success || '').trim() || fallback.success;
  const failure = String(raw.failure || '').trim() || fallback.failure;
  const riskProfile = String(raw.riskProfile || '').trim() || fallback.riskProfile;
  return { typeId, severity, opener, success, failure, riskProfile };
}

function ensureThreeSentences(text, fallbackText) {
  const source = String(text || '').trim();
  const fallback = String(fallbackText || '').trim();
  const working = source || fallback;
  const parts = working
    .replace(/\s+/g, ' ')
    .split(/(?<=[.!?])\s+/)
    .map(s => s.trim())
    .filter(Boolean);

  if (parts.length >= 3) {
    return parts.slice(0, 3).join(' ');
  }
  const safeParts = fallback
    .split(/(?<=[.!?])\s+/)
    .map(s => s.trim())
    .filter(Boolean);
  while (parts.length < 3 && safeParts.length > 0) {
    parts.push(safeParts[parts.length % safeParts.length]);
  }
  while (parts.length < 3) {
    parts.push('Command log ended abruptly.');
  }
  return parts.slice(0, 3).join(' ');
}

function fallbackDeathReport(gameState, eventLog = []) {
  const deathCause = gameState.oxygen <= 0
    ? 'asphyxiation after oxygen systems collapsed'
    : (gameState.hull <= 0
      ? 'catastrophic hull implosion under trench pressure'
      : 'compound systems failure during emergency command');
  const deadCount = Array.isArray(gameState.deadCrew) ? gameState.deadCrew.length : 0;
  const crewLine = deadCount > 0
    ? `${deadCount} crew fatalities were recorded before final loss of control.`
    : 'Crew losses were avoided, but command continuity failed.';
  const historyLine = Array.isArray(eventLog) && eventLog.length > 0
    ? `Final logs reference ${eventLog.slice(0, 2).join(' / ').slice(0, 120)}.`
    : 'Final logs show sustained escalation without successful stabilization.';
  return `${deathCause.charAt(0).toUpperCase()}${deathCause.slice(1)}. ${crewLine} ${historyLine}`;
}

async function runModelForMode(model, type, gameState, node, eventLog) {
  if (type === 'MAP') {
    const prompt = [
      'Return JSON only.',
      'Generate exactly 3 navigation nodes for a roguelike station command game.',
      'Schema: [{"id":"node_1","name":"...","type":"hazard|supply|anomaly|boss","risk":"low|medium|high"}].',
      `Rules: hull=${gameState.hull}, stage=${gameState.stage}.`,
      'If hull < 30, include at least one supply node.',
      'If stage > 3, boss node is allowed.',
      `Context: ${JSON.stringify(gameState)}`
    ].join('\n');
    const resp = await withTimeout(model.generateContent(prompt), 9000);
    return extractJsonBlock(resp.response.text());
  }

  if (type === 'CRISIS') {
    const prompt = [
      'Return JSON only.',
      'Create a crisis payload for an AI director.',
      'Schema: {"typeId":"existing_id","severity":"Minor|Serious|Critical|Cascading","opener":"...","success":"...","failure":"...","riskProfile":"..."}',
      `Allowed typeId list: ${CRISIS_TYPE_IDS.join(', ')}`,
      `Context: ${JSON.stringify(gameState)}`,
      `Node context: ${JSON.stringify(node || {})}`,
      'If resources are high, favor high risk/high reward.',
      'If resources are critical, favor desperate bargain scenarios.'
    ].join('\n');
    const resp = await withTimeout(model.generateContent(prompt), 9000);
    return extractJsonBlock(resp.response.text());
  }

  const prompt = [
    'Return JSON only.',
    'Create a coroner report with exactly three sentences.',
    'Schema: {"report":"Sentence one. Sentence two. Sentence three."}',
    `Context: ${JSON.stringify(gameState)}`,
    `Event log sample: ${JSON.stringify((eventLog || []).slice(0, 20))}`
  ].join('\n');
  const resp = await withTimeout(model.generateContent(prompt), 9000);
  return extractJsonBlock(resp.response.text());
}

export default async function handler(req, res) {
  if (req.method !== 'POST') {
    return safeJson(res, 405, { error: 'Method not allowed. Use POST.' });
  }

  const body = parseBody(req.body);
  if (!body || typeof body !== 'object') {
    return safeJson(res, 400, { error: 'Invalid JSON body.' });
  }

  const type = String(body.type || '').toUpperCase();
  if (!REQUEST_TYPES.has(type)) {
    return safeJson(res, 400, { error: 'Invalid type. Expected CRISIS, MAP, or DEATH_LOG.' });
  }

  const gameState = normalizeGameState(body.gameState || {});
  const node = body.node && typeof body.node === 'object' ? body.node : null;
  const eventLog = Array.isArray(body.eventLog)
    ? body.eventLog.map(v => String(v)).slice(0, 40)
    : [];

  const apiKey = process.env.GEMINI_API_KEY || process.env.GOOGLE_API_KEY;
  if (!apiKey) {
    return safeJson(res, 503, { error: 'Missing API key. Set GEMINI_API_KEY (preferred) or GOOGLE_API_KEY.' });
  }

  const client = new GoogleGenerativeAI(apiKey);
  const model = client.getGenerativeModel({ model: MODEL_NAME });

  try {
    const raw = await runModelForMode(model, type, gameState, node, eventLog);

    if (type === 'MAP') {
      return safeJson(res, 200, normalizeMapResponse(raw, gameState));
    }
    if (type === 'CRISIS') {
      return safeJson(res, 200, normalizeCrisisPayload(raw, gameState, node));
    }

    const fallback = fallbackDeathReport(gameState, eventLog);
    const reportRaw = raw && typeof raw === 'object' ? raw.report : '';
    const report = ensureThreeSentences(reportRaw, fallback);
    return safeJson(res, 200, { report });
  } catch (error) {
    const message = error && error.message ? error.message : 'Director generation failed.';
    if (type === 'MAP') {
      return safeJson(res, 200, normalizeMapResponse(null, gameState));
    }
    if (type === 'CRISIS') {
      return safeJson(res, 200, fallbackDirectedCrisis(gameState, node));
    }
    return safeJson(res, 200, {
      report: ensureThreeSentences('', fallbackDeathReport(gameState, eventLog)),
      fallback: true,
      message
    });
  }
}

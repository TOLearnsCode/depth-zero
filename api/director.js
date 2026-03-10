import { GoogleGenerativeAI } from '@google/generative-ai';

const MODEL_NAME = 'gemini-1.5-flash';
const REQUEST_TYPES = new Set(['CRISIS', 'MAP', 'DEATH_LOG', 'DIALOGUE', 'SCENARIO']);
const SEVERITIES = ['Minor', 'Serious', 'Critical', 'Cascading'];
const MAP_NODE_TYPES = ['hazard', 'supply', 'anomaly', 'boss'];
const MAP_RISKS = ['low', 'medium', 'high'];
const DIALOGUE_KINDS = ['downtime', 'crisis', 'crew', 'ambient', 'story'];
const MODEL_TIMEOUT_MS = 9000;
const MAX_HANDLER_MS = 12000;
const MAX_EVENT_LOG = 40;
const MAX_HISTORY = 30;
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

function capText(value, max = 160) {
  return String(value || '').trim().replace(/\s+/g, ' ').slice(0, max);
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
      ? input.deadCrew.map(v => capText(v, 24)).filter(Boolean).slice(0, 8)
      : [],
    history: Array.isArray(input.history)
      ? input.history.map(v => capText(v, 200)).filter(Boolean).slice(0, MAX_HISTORY)
      : []
  };
}

function sanitizeNode(node) {
  if (!node || typeof node !== 'object') return null;
  const type = MAP_NODE_TYPES.includes(String(node.type || '').toLowerCase())
    ? String(node.type).toLowerCase()
    : 'hazard';
  const risk = MAP_RISKS.includes(String(node.risk || '').toLowerCase())
    ? String(node.risk).toLowerCase()
    : 'medium';
  return {
    id: capText(node.id || 'node', 24),
    name: capText(node.name || 'Unknown Route', 60),
    type,
    risk
  };
}

function sanitizeDialogueInput(dialogue) {
  if (!dialogue || typeof dialogue !== 'object') {
    return { kind: 'downtime', role: null, topic: '', maxLines: 2 };
  }
  const kind = DIALOGUE_KINDS.includes(String(dialogue.kind || '').toLowerCase())
    ? String(dialogue.kind).toLowerCase()
    : 'downtime';
  const roleRaw = String(dialogue.role || '').toLowerCase();
  const role = ['engineer', 'medic', 'security', 'systems'].includes(roleRaw) ? roleRaw : null;
  return {
    kind,
    role,
    topic: capText(dialogue.topic || '', 140),
    maxLines: clamp(Number(dialogue.maxLines || 2), 1, 2)
  };
}

function sanitizeScenarioInput(scenario) {
  if (!scenario || typeof scenario !== 'object') {
    return {
      id: 'scenario',
      name: 'Operational Directive',
      narrative: [],
      choices: []
    };
  }
  const choices = Array.isArray(scenario.choices)
    ? scenario.choices.slice(0, 4).map(choice => ({
      label: capText(choice && choice.label ? choice.label : 'Directive', 60)
    }))
    : [];
  return {
    id: capText(scenario.id || 'scenario', 40),
    name: capText(scenario.name || 'Operational Directive', 80),
    narrative: Array.isArray(scenario.narrative)
      ? scenario.narrative.map(line => capText(line, 180)).filter(Boolean).slice(0, 4)
      : [],
    choices
  };
}

function sanitizeEventLog(eventLog) {
  return Array.isArray(eventLog)
    ? eventLog.map(v => capText(v, 220)).filter(Boolean).slice(0, MAX_EVENT_LOG)
    : [];
}

function extractJsonBlock(rawText) {
  if (!rawText || typeof rawText !== 'string') return null;
  const trimmed = rawText.trim();
  try {
    return JSON.parse(trimmed);
  } catch {
    const fence = trimmed.match(/```json\s*([\s\S]*?)```/i);
    if (fence && fence[1]) {
      try {
        return JSON.parse(fence[1].trim());
      } catch {
        // continue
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
    id: capText(node.id || `node_${idx + 1}`, 24),
    name: capText(node.name || `Sector ${idx + 1}`, 60),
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

  const keyFor = (node) => `${String(node.id)}|${String(node.name).toLowerCase()}|${String(node.type)}`;
  const used = new Set();
  const consumeFallback = () => {
    for (const candidate of fallback) {
      const key = keyFor(candidate);
      if (!used.has(key)) return { ...candidate };
    }
    return {
      id: `node_${Math.floor(Math.random() * 9000) + 1000}`,
      name: `Sector ${Math.floor(Math.random() * 90) + 10}`,
      type: 'hazard',
      risk: 'medium'
    };
  };

  for (let i = 0; i < normalized.length; i++) {
    const key = keyFor(normalized[i]);
    if (used.has(key)) {
      normalized[i] = consumeFallback();
    }
    used.add(keyFor(normalized[i]));
  }

  while (normalized.length < 3) {
    const idx = normalized.length;
    normalized.push({ ...fallback[idx], id: `node_${idx + 1}` });
  }

  const distinctTypes = new Set(normalized.map(node => node.type));
  if (distinctTypes.size < 2 && normalized[2]) {
    const alternate = fallback.find(node => node.type !== normalized[0].type) || { name: 'Signal Bloom', type: 'anomaly', risk: 'medium' };
    normalized[2] = { ...alternate, id: normalized[2].id };
  }

  if (gameState.hull < 30 && !normalized.some(n => n.type === 'supply')) {
    const supplyFallback = fallbackMapNodes({ ...gameState, hull: 10 }).filter(n => n.type === 'supply');
    normalized[2] = { ...pickOne(supplyFallback), id: normalized[2].id };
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
  const opener = capText(raw.opener || fallback.opener, 220) || fallback.opener;
  const success = capText(raw.success || fallback.success, 220) || fallback.success;
  const failure = capText(raw.failure || fallback.failure, 220) || fallback.failure;
  const riskProfile = capText(raw.riskProfile || fallback.riskProfile, 40) || fallback.riskProfile;
  return { typeId, severity, opener, success, failure, riskProfile };
}

function fallbackDialogue(gameState, dialogue) {
  const kind = dialogue.kind || 'downtime';
  if (kind === 'story') {
    return { lines: ['KIMURA: "Directive window is open. Whatever you choose will echo forward."'] };
  }
  if (kind === 'crisis') {
    return { lines: ['VASQUEZ: "No hesitation. Pick and commit."'] };
  }
  if (gameState.tracks.trust <= 3) {
    return { lines: ['OKAFOR: "They still follow orders, but they are asking who command is protecting."'] };
  }
  if (gameState.tracks.signal >= 7) {
    return { lines: ['KIMURA: "Signal drift matched our station clock again. That pattern is not natural."'] };
  }
  return { lines: ['Crew channel: standby checks complete. Morale fragile, response-ready.'] };
}

function normalizeDialogueResponse(raw, gameState, dialogue) {
  const fallback = fallbackDialogue(gameState, dialogue);
  const input = raw && typeof raw === 'object' ? raw : {};
  const lines = Array.isArray(input.lines) ? input.lines : [];
  const normalized = lines
    .map(line => capText(line, 180))
    .filter(Boolean)
    .slice(0, clamp(Number(dialogue.maxLines || 2), 1, 2));
  if (normalized.length > 0) {
    return { lines: normalized };
  }
  return fallback;
}

function fallbackScenarioSkin(scenarioInput) {
  const title = capText(scenarioInput.name || 'Operational Directive', 80);
  const narrative = (Array.isArray(scenarioInput.narrative) ? scenarioInput.narrative : [])
    .map(line => capText(line, 180))
    .filter(Boolean)
    .slice(0, 3);
  const choices = (Array.isArray(scenarioInput.choices) ? scenarioInput.choices : [])
    .slice(0, 4)
    .map(choice => ({
      label: capText(choice.label || 'Directive', 60),
      hint: ''
    }));
  return {
    title,
    narrative: narrative.length > 0 ? narrative : ['Command doctrine review is active.'],
    choices
  };
}

function normalizeScenarioResponse(raw, scenarioInput) {
  const fallback = fallbackScenarioSkin(scenarioInput);
  if (!raw || typeof raw !== 'object') return fallback;

  const title = capText(raw.title || fallback.title, 80) || fallback.title;
  const narrative = (Array.isArray(raw.narrative) ? raw.narrative : fallback.narrative)
    .map(line => capText(line, 180))
    .filter(Boolean)
    .slice(0, 3);

  const rawChoices = Array.isArray(raw.choices) ? raw.choices : fallback.choices;
  const choices = rawChoices.slice(0, Math.max(1, fallback.choices.length || 3)).map((choice, idx) => {
    const fallbackChoice = fallback.choices[idx] || { label: `Directive ${idx + 1}`, hint: '' };
    return {
      label: capText(choice && choice.label ? choice.label : fallbackChoice.label, 60) || fallbackChoice.label,
      hint: capText(choice && choice.hint ? choice.hint : fallbackChoice.hint, 140)
    };
  });

  return {
    title,
    narrative: narrative.length > 0 ? narrative : fallback.narrative,
    choices
  };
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

async function runModelForMode(model, type, gameState, node, eventLog, dialogue, scenarioInput) {
  if (type === 'MAP') {
    const prompt = [
      'You are the DEPTH ZERO AI Director. Return strict JSON only.',
      'Schema: [{"id":"node_1","name":"...","type":"hazard|supply|anomaly|boss","risk":"low|medium|high"}].',
      'Exactly 3 nodes. No markdown. No extra keys.',
      `Rules: hull=${gameState.hull}, stage=${gameState.stage}.`,
      'If hull < 30, include at least one supply node.',
      'If stage > 3, boss node is allowed but not required.',
      `Context: ${JSON.stringify(gameState)}`
    ].join('\n');
    const resp = await withTimeout(model.generateContent(prompt), MODEL_TIMEOUT_MS);
    return extractJsonBlock(resp.response.text());
  }

  if (type === 'CRISIS') {
    const prompt = [
      'You are the DEPTH ZERO AI Director. Return strict JSON only.',
      'Schema: {"typeId":"existing_id","severity":"Minor|Serious|Critical|Cascading","opener":"...","success":"...","failure":"...","riskProfile":"high_risk_high_reward|desperate_bargain|balanced"}',
      `Allowed typeId list: ${CRISIS_TYPE_IDS.join(', ')}`,
      'No markdown. No extra keys.',
      'Text style rules: tense, short, operational; each line <= 180 chars.',
      `Context: ${JSON.stringify(gameState)}`,
      `Node context: ${JSON.stringify(node || {})}`,
      'If resources are high, favor high risk/high reward scenarios.',
      'If resources are critical, favor desperate bargain scenarios.'
    ].join('\n');
    const resp = await withTimeout(model.generateContent(prompt), MODEL_TIMEOUT_MS);
    return extractJsonBlock(resp.response.text());
  }

  if (type === 'DIALOGUE') {
    const prompt = [
      'You are writing DEPTH ZERO crew chatter. Return strict JSON only.',
      'Schema: {"lines":["...","..."]}',
      `Generate exactly ${dialogue.maxLines} line(s). No markdown. No extra keys.`,
      'Tone: terse, tense, sci-fi operations log.',
      'Line constraints: each line <= 160 chars, no profanity.',
      `Dialogue context: ${JSON.stringify(dialogue)}`,
      `Game context: ${JSON.stringify(gameState)}`
    ].join('\n');
    const resp = await withTimeout(model.generateContent(prompt), MODEL_TIMEOUT_MS);
    return extractJsonBlock(resp.response.text());
  }

  if (type === 'SCENARIO') {
    const targetChoices = Math.max(1, (scenarioInput.choices || []).length || 3);
    const prompt = [
      'You are writing DEPTH ZERO story-scenario copy. Return strict JSON only.',
      `Schema: {"title":"...","narrative":["...","..."],"choices":[{"label":"...","hint":"..."}]}`,
      `Rules: 1 title, 1-3 narrative lines, exactly ${targetChoices} choices.`,
      'No markdown. No extra keys.',
      'Keep choices mechanically neutral (flavor only): do not change game effects.',
      'Each line <= 160 chars.',
      `Scenario seed: ${JSON.stringify(scenarioInput)}`,
      `Game context: ${JSON.stringify(gameState)}`
    ].join('\n');
    const resp = await withTimeout(model.generateContent(prompt), MODEL_TIMEOUT_MS);
    return extractJsonBlock(resp.response.text());
  }

  const prompt = [
    'You are the DEPTH ZERO coroner system. Return strict JSON only.',
    'Schema: {"report":"Sentence one. Sentence two. Sentence three."}',
    'Report must be exactly 3 sentences. No markdown. No extra keys.',
    `Context: ${JSON.stringify(gameState)}`,
    `Event log sample: ${JSON.stringify((eventLog || []).slice(0, 20))}`
  ].join('\n');
  const resp = await withTimeout(model.generateContent(prompt), MODEL_TIMEOUT_MS);
  return extractJsonBlock(resp.response.text());
}

export default async function handler(req, res) {
  const requestStart = Date.now();
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST');
    return safeJson(res, 405, { error: 'Method not allowed. Use POST.' });
  }

  const body = parseBody(req.body);
  if (!body || typeof body !== 'object') {
    return safeJson(res, 400, { error: 'Invalid JSON body.' });
  }

  const type = String(body.type || '').toUpperCase();
  if (!REQUEST_TYPES.has(type)) {
    return safeJson(res, 400, { error: 'Invalid type. Expected CRISIS, MAP, DEATH_LOG, DIALOGUE, or SCENARIO.' });
  }

  if (!body.gameState || typeof body.gameState !== 'object') {
    return safeJson(res, 400, { error: 'gameState object is required.' });
  }

  const gameState = normalizeGameState(body.gameState);
  const node = sanitizeNode(body.node);
  const dialogue = sanitizeDialogueInput(body.dialogue);
  const scenarioInput = sanitizeScenarioInput(body.scenario);
  const eventLog = sanitizeEventLog(body.eventLog);

  const apiKey = process.env.GEMINI_API_KEY || process.env.GOOGLE_API_KEY;
  if (!apiKey) {
    return safeJson(res, 503, { error: 'Missing API key. Set GEMINI_API_KEY (preferred) or GOOGLE_API_KEY.' });
  }

  const client = new GoogleGenerativeAI(apiKey);
  const model = client.getGenerativeModel({ model: MODEL_NAME });

  try {
    const raw = await runModelForMode(model, type, gameState, node, eventLog, dialogue, scenarioInput);
    if (Date.now() - requestStart > MAX_HANDLER_MS) {
      throw new Error('DIRECTOR_HANDLER_TIMEOUT');
    }

    if (type === 'MAP') {
      return safeJson(res, 200, normalizeMapResponse(raw, gameState));
    }
    if (type === 'CRISIS') {
      return safeJson(res, 200, normalizeCrisisPayload(raw, gameState, node));
    }
    if (type === 'DIALOGUE') {
      return safeJson(res, 200, normalizeDialogueResponse(raw, gameState, dialogue));
    }
    if (type === 'SCENARIO') {
      return safeJson(res, 200, normalizeScenarioResponse(raw, scenarioInput));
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
      return safeJson(res, 200, { ...fallbackDirectedCrisis(gameState, node), fallback: true, message });
    }
    if (type === 'DIALOGUE') {
      return safeJson(res, 200, { ...fallbackDialogue(gameState, dialogue), fallback: true, message });
    }
    if (type === 'SCENARIO') {
      return safeJson(res, 200, { ...fallbackScenarioSkin(scenarioInput), fallback: true, message });
    }
    return safeJson(res, 200, {
      report: ensureThreeSentences('', fallbackDeathReport(gameState, eventLog)),
      fallback: true,
      message
    });
  }
}

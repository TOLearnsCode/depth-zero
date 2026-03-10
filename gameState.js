// ============================================================
// DEPTH ZERO — gameState.js
// Single source of truth for all game data
// ============================================================

const GameState = (() => {
  // ---- Constants ----
  const STORAGE_KEY_LEADERBOARD = 'depthzero_leaderboard';
  const STORAGE_KEY_TOTAL_RUNS = 'depthzero_total_runs';
  const STORAGE_KEY_FILE_ZERO = 'depthzero_file_zero_unlocked';
  const STORAGE_KEY_PERMANENT_BUFF = 'depthzero_permanent_buff';
  const STORAGE_KEY_ABYSSAL_DATA = 'depthzero_abyssal_data';
  const STORAGE_KEY_UPGRADES = 'depthzero_upgrades';

  const ZONES = [
    'Control Room',
    'Engine Bay',
    'Medical Wing',
    'Security Deck',
    'Life Support',
    'Drill Bay',
    'Comms Tower'
  ];

  const CREW_ROLES = {
    engineer: {
      name: 'Engineer',
      shortName: 'Eng',
      fullName: 'Chen',
      personality: 'Methodical, calm under pressure',
      trait: 'Perfectionist — takes 10% longer but never makes mistakes',
      secret: 'Chen designed Hadal-6\'s drill array. He knows it was built to reach something specific.',
      relationships: {
        medic: 'Respects Okafor — she patched him up twice during construction',
        security: 'Wary of Vasquez — thinks she\'s hiding something about the mission brief',
        systems: 'Trusts Kimura implicitly — they built the station\'s core systems together'
      },
      dialogue: {
        assigned: [
          'CHEN: "On it. Give me thirty seconds."',
          'CHEN: "I know this system. Let me work."',
          'CHEN: "Understood. Moving to the problem now."',
          'CHEN: "Copy. I\'ll make it hold, but this won\'t be pretty."',
          'CHEN: "Routing tools to that sector. Keep everyone clear of the bay."'
        ],
        injured: [
          'CHEN: "I can still... work. Just give me a minute."',
          'CHEN: "Arm\'s not right but I can use the other one."',
          'CHEN: "Don\'t pull me off the line. I\'m fine."',
          'CHEN: "I\'m leaking more than the pipe is. Still working."',
          'CHEN: "Painkillers can wait. Hull pressure can\'t."'
        ],
        death: [
          'The engineer\'s hand slips from the console.',
          'Chen\'s last act was sealing the pressure valve.',
          'The station groans. It knows it lost its best mechanic.'
        ],
        idle: [
          'CHEN: "Deck plates are vibrating again. That\'s not normal for this depth."',
          'CHEN: "I\'ve been recalibrating the drill bearings. Something doesn\'t add up about the geology down here."',
          'CHEN: "When we get topside, I\'m never going deeper than a swimming pool again."',
          'CHEN: "Anyone else notice the hull flexing more than specs allow? No? Just me then."',
          'CHEN: "I filed three maintenance reports. Surface approved none of them."',
          'CHEN: "The drill torque curve keeps peaking in the same pattern. That\'s not geology, that\'s intent."'
        ]
      },
      exclusiveAction: 'Repairs hull pressure seals and reroutes power systems',
      crisisTypes: ['hull', 'power', 'structural']
    },
    medic: {
      name: 'Medic',
      shortName: 'Med',
      fullName: 'Okafor',
      personality: 'Compassionate, sharp instincts',
      trait: 'Intuitive — can sense when crew morale is about to break',
      secret: 'Okafor found anomalous tissue samples in the specimen lab. They don\'t match any known species.',
      relationships: {
        engineer: 'Maternal protectiveness — Chen pushes himself too hard',
        security: 'Uneasy alliance — Vasquez\'s methods are too aggressive for her taste',
        systems: 'Concerned about Kimura — she hasn\'t been sleeping since Day 280'
      },
      dialogue: {
        assigned: [
          'OKAFOR: "I\'ll handle it. Keep everyone else clear."',
          'OKAFOR: "Medical response, moving now."',
          'OKAFOR: "Let me through. I know what to do."',
          'OKAFOR: "If this spreads, we lose the station. I\'m on it."',
          'OKAFOR: "Stabilising first, questions later."'
        ],
        injured: [
          'OKAFOR: "Physician, heal thyself... easier said than done."',
          'OKAFOR: "I\'ve treated worse. On myself, even."',
          'OKAFOR: "I\'ll be back on my feet. Just need a moment."',
          'OKAFOR: "I can triage with one hand. Keep feeding me vitals."',
          'OKAFOR: "I\'m not out. Just slower."'
        ],
        death: [
          'Okafor\'s monitors flatline. The medical wing falls silent.',
          'She spent her last breath giving instructions to save someone else.',
          'The crew has lost its healer. And its heart.'
        ],
        idle: [
          'OKAFOR: "Everyone drink water. Yes, that\'s an order."',
          'OKAFOR: "I\'ve been reviewing the psychological baseline reports. We\'re all drifting."',
          'OKAFOR: "The specimens in Lab 3... I don\'t think they\'re entirely dead."',
          'OKAFOR: "Has anyone checked on Kimura? She was muttering to herself in the comms room."',
          'OKAFOR: "Sleep debt is now a medical emergency. Nobody is exempt."',
          'OKAFOR: "If command hid part of this mission, they hid the casualty model too."'
        ]
      },
      exclusiveAction: 'Treats injured crew and manages pathogen outbreaks',
      crisisTypes: ['infection', 'injury', 'pathogen']
    },
    security: {
      name: 'Security Officer',
      shortName: 'Sec',
      fullName: 'Vasquez',
      personality: 'Stoic, quick to act',
      trait: 'Hypervigilant — first to notice when something is wrong',
      secret: 'Vasquez received a secondary mission brief that the others don\'t know about. She hasn\'t opened it yet.',
      relationships: {
        engineer: 'Respects Chen\'s discipline but thinks he\'s too trusting of the station',
        medic: 'Protective of Okafor — she\'s the most vulnerable in a crisis',
        systems: 'Suspicious of Kimura since the Day 288 incident. Something changed in her.'
      },
      dialogue: {
        assigned: [
          'VASQUEZ: "Moving. Stay behind me."',
          'VASQUEZ: "I\'ve got this. Nobody else needs to be at risk."',
          'VASQUEZ: "Copy that. Engaging now."',
          'VASQUEZ: "I\'ll take point. Lock every door behind me."',
          'VASQUEZ: "Containment team is me today. Keep cameras online."'
        ],
        injured: [
          'VASQUEZ: "It\'s nothing. I\'ve had worse in training."',
          'VASQUEZ: "Still combat effective. Don\'t sideline me."',
          'VASQUEZ: "Patch it up later. We\'ve got bigger problems."',
          'VASQUEZ: "I can still pull a trigger. That\'s enough."',
          'VASQUEZ: "Bleeding is manageable. Losing control isn\'t."'
        ],
        death: [
          'Vasquez went down fighting. She wouldn\'t have wanted it any other way.',
          'The security cameras show her last stand. She bought the others time.',
          'Her sidearm clatters to the deck. The station just got more dangerous.'
        ],
        idle: [
          'VASQUEZ: "I keep hearing something in the lower decks. Could be structural. Could be not."',
          'VASQUEZ: "Ran a perimeter check. All sealed, but the pressure readings on Deck 7 are off."',
          'VASQUEZ: "Anyone else feel like we\'re being watched? Forget it. Just the depth talking."',
          'VASQUEZ: "I was military before this posting. They told me this was a research assignment. Research."',
          'VASQUEZ: "I found a sealed locker with no inventory tag. That\'s never good."',
          'VASQUEZ: "Discipline is thinning out. Fear always looks for a leader."'
        ]
      },
      exclusiveAction: 'Handles psychological breakdowns and containment breaches',
      crisisTypes: ['breakdown', 'containment', 'sabotage']
    },
    systems: {
      name: 'Systems Officer',
      shortName: 'Sys',
      fullName: 'Kimura',
      personality: 'Analytical, rarely wrong',
      trait: 'Pattern recognition — notices connections others miss',
      secret: 'On Day 288, Kimura decoded a fragment of the signal. She hasn\'t told anyone what it said.',
      relationships: {
        engineer: 'Deep trust — Chen is the only one who doesn\'t question her decisions',
        medic: 'Avoids Okafor — doesn\'t want a psych evaluation right now',
        security: 'Knows Vasquez is watching her. Doesn\'t blame her.'
      },
      dialogue: {
        assigned: [
          'KIMURA: "I see the problem. Rerouting now."',
          'KIMURA: "Already on it. Saw it coming in the data."',
          'KIMURA: "Acknowledged. Systems responding."',
          'KIMURA: "Parsing fault tree. I can close this in one pass."',
          'KIMURA: "Telemetry locked. Applying correction now."'
        ],
        injured: [
          'KIMURA: "My hands... I can still type. Mostly."',
          'KIMURA: "The data doesn\'t care if I\'m hurt. Neither do I."',
          'KIMURA: "I need to stay at my station. The patterns — I almost have it."',
          'KIMURA: "Vision blur is temporary. Signal lock is not."',
          'KIMURA: "I can stabilize this if the room stops moving."'
        ],
        death: [
          'Kimura\'s console goes dark. The patterns she was chasing die with her.',
          'She whispered something at the end. No one was close enough to hear it.',
          'The station\'s systems begin behaving erratically. They\'ve lost their interpreter.'
        ],
        idle: [
          'KIMURA: "The signal changed again last night. Third time this week."',
          'KIMURA: "I\'ve been mapping the interference patterns. They\'re not random. They\'re structured."',
          'KIMURA: "Day 288 keeps coming back to me. What I decoded... it wasn\'t a message. It was a name."',
          'KIMURA: "Surface hasn\'t responded in six hours. That\'s within normal variance. Probably."',
          'KIMURA: "I traced the noise floor. There\'s a second signal under the first one."',
          'KIMURA: "The station clocks drift toward the same timestamp every night: 03:17."'
        ]
      },
      exclusiveAction: 'Manages comms failures, hacking events, and navigation crises',
      crisisTypes: ['comms', 'navigation', 'hacking']
    }
  };

  const SEVERITY_LEVELS = ['Minor', 'Serious', 'Critical', 'Cascading'];

  const SEVERITY_TIMERS = {
    Minor: 60,
    Serious: 45,
    Critical: 30,
    Cascading: 25
  };

  const SEVERITY_DAMAGE = {
    Minor: { hull: 5, power: 5 },
    Serious: { hull: 10, power: 8 },
    Critical: { hull: 20, power: 15 },
    Cascading: { hull: 25, power: 20 }
  };

  // ---- Mutable Game State ----
  let state = {};

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function emitEvent(name, detail) {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    try {
      window.dispatchEvent(new CustomEvent(name, { detail }));
    } catch {
      // Ignore event dispatch failures in non-browser contexts.
    }
  }

  function createFreshState() {
    const hasPermanentBuff = localStorage.getItem(STORAGE_KEY_PERMANENT_BUFF) === 'true';
    return {
      // Station vitals
      hull: 100,
      power: 100,
      oxygen: 100,
      depth: 11000,

      // Crew — each has status: 'active', 'injured', 'dead' and health: 0-100
      crew: {
        engineer: { status: 'active', name: 'Chen', health: 100, upgrades: [] },
        medic: { status: 'active', name: 'Okafor', health: 100, upgrades: [] },
        security: { status: 'active', name: 'Vasquez', health: 100, upgrades: [] },
        systems: { status: 'active', name: 'Kimura', health: 100, upgrades: [] }
      },

      // Supplies
      repairKits: 3,
      medPacks: 3,
      oxygenCanisters: 2,

      // Run progress
      stage: 1,
      crisisIndex: 0,        // 0–4 within a stage
      crisesCleared: 0,       // within current stage
      crisisSkipped: 0,       // within current stage
      totalCrisesCleared: 0,
      totalPerfectClears: 0,
      crisisStreak: 0,
      highestStreak: 0,

      // Active crisis state
      activeCrisis: null,
      activeCrisisTimer: null,  // remaining seconds
      activeCrisisActions: [],
      crisisStartTime: null,
      crisisHullBefore: null,
      crisisCrewInjured: false,
      crisisWastedAction: false,
      actionsUsedThisCrisis: 0,

      // Cascading — second crisis in stage 3+
      secondaryCrisis: null,

      // Tracking for secret scenarios
      consecutiveNoInjury: 0,  // for "Signal From Below"
      systemsOfficerDied: false, // for "The Unresponsive"
      unresponsiveActive: false,
      signalFromBelowTriggered: false,
      fileZeroUnlocked: localStorage.getItem(STORAGE_KEY_FILE_ZERO) === 'true',

      // Permanent buff from File Zero
      permanentBuff: hasPermanentBuff,

      // Event log entries
      eventLog: [],

      // Consequence flags — set by actions, checked by crisisEngine
      flags: {},

      // ---- Story Tracks (Phase 2 Redesign) ----
      // Each track ranges 0–10, starts at 5 (neutral)
      tracks: {
        trust: 5,   // crew trust in AI — high = better execution, low = refusal/delay
        drill: 5,   // how hard we push the project — high = nastier deep-origin crises, stronger rewards
        signal: 5   // interaction with the unknown signal — high = anomalies, hallucinations
      },

      // Hidden narrative trackers
      mutinyRisk: 0,            // 0-10, rises with anti-crew behaviour under low trust
      infectedRole: null,       // 'engineer' | 'medic' | 'security' | 'systems' | null
      infectedRevealed: false,  // becomes true once identity-breach chain starts

      // Lightweight per-crew relationship system (0-10)
      crewRelationships: {
        engineer: 5,
        medic: 5,
        security: 5,
        systems: 5
      },

      // Delayed consequence queue — payloads triggered after N crises
      delayedEchoQueue: [],

      // Run timeline nodes for post-run recap
      timelineNodes: [],
      blackboxLog: [],
      pointOfNoReturnNodeId: null,
      stageBreachAutoRepaired: {},
      overrideStats: {
        holdSuccess: 0,
        holdFail: 0,
        keySequenceSuccess: 0,
        keySequenceFail: 0,
        gridSuccess: 0,
        gridFail: 0
      },

      // End-run badges/titles
      runBadges: [],

      // Weekly mutator snapshot for this run
      weeklyMutator: {
        enabled: false,
        weekKey: '',
        seed: '',
        modifiers: []
      },

      // Compromised zones — zones that have been damaged by player choices
      // Each zone maps to a severity multiplier and optional descriptors
      // e.g. { 'Engine Bay': { level: 1, label: 'COMPROMISED', source: 'coolant_leak' } }
      compromisedZones: {},

      // Scheduled crises — future crises guaranteed by player choices
      // Each entry: { crisisTypeId, stagesFromNow, severity, source, description }
      scheduledCrises: [],

      // Locked crew — crew members temporarily locked by action choices
      // e.g. { systems: { turnsRemaining: 2, reason: 'Manual Helm' } }
      lockedCrew: {},

      // Track history for eulogy — records key moments
      trackHistory: [],

      // Recent crisis memory — used to reduce repetition in crisis generation
      recentCrises: [],

      // Run state
      gameOver: false,
      gameOverReason: '',
      runActive: false,

      // Crisis performance tracking per stage
      stagePerfectCrises: 0,

      // Stage history for scoring
      stagesCompleted: 0
    };
  }

  // ---- Public API ----

  function init() {
    state = createFreshState();
    if (state.permanentBuff) {
      // Permanent buff: +5 starting hull, +5 starting power, +1 repair kit
      state.hull = Math.min(100, state.hull + 5);
      state.power = Math.min(100, state.power + 5);
      state.repairKits += 1;
    }
    applyMetaUpgrades(state);
    state.runActive = true;
    return state;
  }

  function get() {
    return state;
  }

  function isGameOver() {
    return !!(state && state.gameOver);
  }

  function makeBlackboxSnapshot() {
    return {
      hull: state.hull,
      power: state.power,
      oxygen: state.oxygen,
      stage: state.stage,
      crisisIndex: state.crisisIndex,
      tracks: { ...state.tracks }
    };
  }

  function addBlackboxNode(node) {
    if (!node) return null;
    const entry = {
      id: node.id || `bb_${Date.now()}_${Math.floor(Math.random() * 10000)}`,
      time: Date.now(),
      stage: state.stage,
      crisisIndex: state.crisisIndex,
      type: node.type || 'event',
      title: node.title || 'Event',
      detail: node.detail || '',
      tone: node.tone || 'neutral',
      snapshot: node.snapshot || makeBlackboxSnapshot()
    };
    state.blackboxLog.push(entry);
    if (state.blackboxLog.length > 120) {
      state.blackboxLog.shift();
    }
    emitEvent('dz:blackbox-node', {
      node: { ...entry },
      pointOfNoReturn: state.pointOfNoReturnNodeId === entry.id
    });
    return entry;
  }

  function markPointOfNoReturn(stat, before, after) {
    if (before > 0 && after <= 0 && !state.pointOfNoReturnNodeId) {
      const node = addBlackboxNode({
        type: 'point_of_no_return',
        title: 'POINT OF NO RETURN',
        detail: `${String(stat).toUpperCase()} reached 0.`,
        tone: 'danger'
      });
      if (node) {
        state.pointOfNoReturnNodeId = node.id;
        emitEvent('dz:blackbox-node', {
          node: { ...node },
          pointOfNoReturn: true
        });
      }
    }
  }

  // ---- Resource Modifiers ----

  function modifyHull(delta, source = 'system') {
    const before = state.hull;
    state.hull = Math.max(0, Math.min(100, state.hull + delta));
    const after = state.hull;
    const appliedDelta = after - before;
    if (appliedDelta !== 0) {
      emitEvent('dz:stat-change', {
        stat: 'hull',
        before,
        after,
        delta: appliedDelta,
        source
      });
    }
    markPointOfNoReturn('hull', before, after);
    if (state.hull <= 0) {
      triggerGameOver('Catastrophic hull implosion. Hadal-6 is lost.');
    }
    return state.hull;
  }

  function modifyPower(delta, source = 'system') {
    const before = state.power;
    state.power = Math.max(0, Math.min(100, state.power + delta));
    const after = state.power;
    const appliedDelta = after - before;
    if (appliedDelta !== 0) {
      emitEvent('dz:stat-change', {
        stat: 'power',
        before,
        after,
        delta: appliedDelta,
        source
      });
    }
    markPointOfNoReturn('power', before, after);
    return state.power;
  }

  function modifyOxygen(delta, source = 'system') {
    const before = state.oxygen;
    state.oxygen = Math.max(0, Math.min(100, state.oxygen + delta));
    const after = state.oxygen;
    const appliedDelta = after - before;
    if (appliedDelta !== 0) {
      emitEvent('dz:stat-change', {
        stat: 'oxygen',
        before,
        after,
        delta: appliedDelta,
        source
      });
    }
    markPointOfNoReturn('oxygen', before, after);
    if (state.oxygen <= 0) {
      triggerGameOver('Oxygen depleted. No survivors.');
    }
    return state.oxygen;
  }

  function useRepairKit() {
    if (state.repairKits > 0) {
      state.repairKits--;
      return true;
    }
    return false;
  }

  function useMedPack() {
    if (state.medPacks > 0) {
      state.medPacks--;
      return true;
    }
    return false;
  }

  function useOxygenCanister() {
    if (state.oxygenCanisters > 0) {
      state.oxygenCanisters--;
      return true;
    }
    return false;
  }

  // ---- Crew Management ----

  function injureCrew(role) {
    if (state.crew[role] && state.crew[role].status !== 'dead') {
      const c = state.crew[role];
      c.health = Math.max(0, c.health - 35);
      if (c.health <= 0) {
        return killCrew(role);
      }
      c.status = c.health <= 30 ? 'critical' : 'injured';
      state.crisisCrewInjured = true;
      modifyRelationship(role, c.status === 'critical' ? -2 : -1);
      if (state.tracks.trust <= 3) {
        modifyMutinyRisk(1);
      }
      return true;
    }
    return false;
  }

  function killCrew(role) {
    if (state.crew[role] && state.crew[role].status !== 'dead') {
      state.crew[role].status = 'dead';
      state.crew[role].health = 0;
      modifyRelationship(role, -3);
      if (state.tracks.trust <= 4) {
        modifyMutinyRisk(2);
      }
      if (role === 'systems') {
        state.systemsOfficerDied = true;
      }
      // Check if all crew dead
      const allDead = Object.values(state.crew).every(c => c.status === 'dead');
      if (allDead) {
        triggerGameOver('All crew lost. Station unmanned. Hadal-6 drifts into silence.');
      }
      return true;
    }
    return false;
  }

  function healCrew(role) {
    if (state.crew[role] && (state.crew[role].status === 'injured' || state.crew[role].status === 'critical')) {
      state.crew[role].status = 'active';
      state.crew[role].health = Math.min(100, state.crew[role].health + 40);
      modifyRelationship(role, 1);
      return true;
    }
    return false;
  }

  function healAllInjured() {
    Object.keys(state.crew).forEach(role => {
      if (state.crew[role].status === 'injured' || state.crew[role].status === 'critical') {
        state.crew[role].status = 'active';
        state.crew[role].health = Math.min(100, state.crew[role].health + 40);
      }
    });
  }

  function getActiveCrew() {
    return Object.entries(state.crew)
      .filter(([_, c]) => c.status === 'active')
      .map(([role, c]) => ({ role, ...c }));
  }

  function getAliveCrewCount() {
    return Object.values(state.crew).filter(c => c.status !== 'dead').length;
  }

  function getCrewStatus(role) {
    const c = state.crew[role];
    if (!c) return 'dead';
    return c.status;
  }

  function addCrewUpgrade(role, upgrade) {
    if (state.crew[role]) {
      state.crew[role].upgrades.push(upgrade);
    }
  }

  function crewHasUpgrade(role, upgradeId) {
    return state.crew[role] && state.crew[role].upgrades.some(u => u.id === upgradeId);
  }

  // ---- Crisis Tracking ----

  function setActiveCrisis(crisis) {
    state.activeCrisis = crisis;
    state.activeCrisisTimer = crisis.timeLimit;
    state.crisisStartTime = Date.now();
    state.crisisHullBefore = state.hull;
    state.crisisCrewInjured = false;
    state.crisisWastedAction = false;
    state.actionsUsedThisCrisis = 0;
    
    if (!state.flags) state.flags = {};
    state.flags['crisis_imperfect_choice'] = false;

    // Keep short memory of recent crisis type/zone for anti-repetition weighting.
    const crisisType = crisis && crisis.type ? crisis.type.id : null;
    if (crisisType && crisis.zone) {
      state.recentCrises.push({ type: crisisType, zone: crisis.zone });
      if (state.recentCrises.length > 8) {
        state.recentCrises.shift();
      }
    }
  }

  function clearActiveCrisis() {
    state.activeCrisis = null;
    state.activeCrisisTimer = null;
    state.activeCrisisActions = [];
    state.crisisStartTime = null;
  }

  function setSecondaryCrisis(crisis) {
    state.secondaryCrisis = crisis;
  }

  function clearSecondaryCrisis() {
    state.secondaryCrisis = null;
  }

  // ---- Stage Progression ----

  function advanceCrisisIndex() {
    state.crisisIndex++;
    // Stage completion is handled by ui.js checking crisisIndex >= 5
  }

  function recordCrisisCleared(perfect) {
    state.crisesCleared++;
    state.totalCrisesCleared++;
    if (perfect) {
      state.stagePerfectCrises++;
      state.totalPerfectClears++;
    }
  }

  function recordCrisisSkipped() {
    state.crisisSkipped++;
    modifyHull(-15); // skipping costs 15% hull
  }

  function completeStage() {
    state.stagesCompleted++;
    state.stage++;
    state.depth += 250;
    state.crisisIndex = 0;
    state.crisesCleared = 0;
    state.crisisSkipped = 0;
    state.stagePerfectCrises = 0;
    // Heal injured crew between stages
    healAllInjured();
    // Signal decays by 1 each stage (it doesn't persist easily)
    modifyTrack('signal', -1);
    // Tick down locked crew
    tickLockedCrew();
    // Tick down scheduled crises
    tickScheduledCrises();
  }

  // ---- Perfect Clear Checks ----

  function checkPerfectClear() {
    const rewards = [];
    const s = state;

    // No crew injury during crisis
    if (!s.crisisCrewInjured) {
      s.consecutiveNoInjury++;
      rewards.push({ type: 'medpack', label: '+1 Med Pack (no crew injury)' });
      s.medPacks++;
    } else {
      s.consecutiveNoInjury = 0;
    }

    // Resolved under half the time limit
    if (s.activeCrisis) {
      const elapsed = (Date.now() - s.crisisStartTime) / 1000;
      const halfTime = s.activeCrisis.timeLimit / 2;
      if (elapsed <= halfTime) {
        rewards.push({ type: 'power', label: '+10% Power (speed bonus)' });
        modifyPower(10);
      }
    }

    // No hull damage taken
    if (s.hull >= s.crisisHullBefore) {
      rewards.push({ type: 'repairkit', label: '+1 Repair Kit (no hull damage)' });
      s.repairKits++;
    }

    // Perfect clear requires all 3 conditions and no imperfect choice penalty.
    const isPerfect = rewards.length === 3 && !(s.flags && s.flags['crisis_imperfect_choice']);

    // If perfect, award a crew upgrade
    if (isPerfect) {
      rewards.push({ type: 'upgrade', label: 'Crew upgrade earned (perfect clear)' });
    }

    return { rewards, isPerfect };
  }

  // ---- Secret Scenario Checks ----

  function checkSecretScenarios() {
    const triggered = [];

    // "Signal From Below" — 3 consecutive crises with zero crew injury
    if (state.consecutiveNoInjury >= 3 && !state.signalFromBelowTriggered) {
      triggered.push('signalFromBelow');
    }

    // "The Unresponsive" — Systems Officer died
    if (state.systemsOfficerDied && !state.unresponsiveActive) {
      triggered.push('theUnresponsive');
    }

    // "Hadal-6 File Zero" — 10+ total runs
    const totalRuns = getTotalRuns();
    if (totalRuns >= 10 && !state.fileZeroUnlocked) {
      triggered.push('fileZero');
    }

    return triggered;
  }

  // ---- Game Over ----

  function triggerGameOver(reason) {
    if (state.gameOver) return;
    state.gameOver = true;
    state.gameOverReason = reason;
    state.runActive = false;
    saveRun();
  }

  // ---- Scoring ----

  function calculateScore() {
    const stages = state.stagesCompleted;
    const hull = state.hull;
    const crewAlive = getAliveCrewCount();
    const perfects = state.totalPerfectClears;
    const streakBonus = state.highestStreak * 12;
    // Track bonuses: high trust = crew cohesion bonus, high drill = ambition bonus
    const trustBonus = state.tracks.trust >= 7 ? 50 : (state.tracks.trust <= 3 ? -25 : 0);
    const drillBonus = state.tracks.drill >= 7 ? 30 : 0;
    return (stages * 100) + (hull * 10) + (crewAlive * 50) + (perfects * 25) + trustBonus + drillBonus + streakBonus;
  }

  function calculateGrade() {
    const score = calculateScore();
    if (score >= 800) return 'S';
    if (score >= 600) return 'A';
    if (score >= 400) return 'B';
    if (score >= 200) return 'C';
    return 'F';
  }

  // ---- Persistence ----

  function saveRun() {
    const abyssalEarned = calculateAbyssalDataEarned();
    const newTotal = addAbyssalData(abyssalEarned);

    const runData = {
      score: calculateScore(),
      grade: calculateGrade(),
      stages: state.stagesCompleted,
      hull: state.hull,
      crewAlive: getAliveCrewCount(),
      totalCrisesCleared: state.totalCrisesCleared,
      perfectClears: state.totalPerfectClears,
      highestStreak: state.highestStreak,
      reason: state.gameOverReason,
      date: new Date().toISOString(),
      tracks: { ...state.tracks },
      compromisedZones: Object.keys(state.compromisedZones),
      badges: (state.runBadges || []).slice(),
      timeline: (state.timelineNodes || []).slice(-20),
      blackbox: (state.blackboxLog || []).slice(-40),
      pointOfNoReturnNodeId: state.pointOfNoReturnNodeId || null,
      weeklyMutator: state.weeklyMutator && state.weeklyMutator.enabled
        ? {
            enabled: true,
            weekKey: state.weeklyMutator.weekKey || '',
            seed: state.weeklyMutator.seed || '',
            modifiers: (state.weeklyMutator.modifiers || []).map(mod => ({ id: mod.id, name: mod.name }))
          }
        : { enabled: false, weekKey: '', seed: '', modifiers: [] },
      abyssalEarned,
      abyssalTotal: newTotal
    };

    // Update leaderboard
    const leaderboard = getLeaderboard();
    leaderboard.push(runData);
    leaderboard.sort((a, b) => b.score - a.score);
    const top5 = leaderboard.slice(0, 5);
    localStorage.setItem(STORAGE_KEY_LEADERBOARD, JSON.stringify(top5));

    // Increment total runs
    const totalRuns = getTotalRuns() + 1;
    localStorage.setItem(STORAGE_KEY_TOTAL_RUNS, totalRuns.toString());

    // Check File Zero unlock
    if (totalRuns >= 10 && !state.fileZeroUnlocked) {
      localStorage.setItem(STORAGE_KEY_FILE_ZERO, 'true');
      state.fileZeroUnlocked = true;
    }

    return runData;
  }

  function getLeaderboard() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY_LEADERBOARD)) || [];
    } catch {
      return [];
    }
  }

  function getTotalRuns() {
    return parseInt(localStorage.getItem(STORAGE_KEY_TOTAL_RUNS) || '0', 10);
  }

  function unlockPermanentBuff() {
    localStorage.setItem(STORAGE_KEY_PERMANENT_BUFF, 'true');
    state.permanentBuff = true;
  }

  // ---- Abyssal Data (Meta Currency) ----

  const META_UPGRADES = [
    { id: 'hull_plating',    name: 'Reinforced Hull Plating',  cost: 30,  desc: '+5% starting hull',          apply: s => { s.hull = Math.min(100, s.hull + 5); } },
    { id: 'power_cells',     name: 'Surplus Power Cells',      cost: 30,  desc: '+5% starting power',          apply: s => { s.power = Math.min(100, s.power + 5); } },
    { id: 'extra_repairkit', name: 'Emergency Repair Cache',   cost: 50,  desc: '+1 starting repair kit',      apply: s => { s.repairKits += 1; } },
    { id: 'extra_medpack',   name: 'Field Medic Surplus',      cost: 50,  desc: '+1 starting med pack',        apply: s => { s.medPacks += 1; } },
    { id: 'extra_o2',        name: 'Backup O2 Reserve',        cost: 40,  desc: '+1 starting O2 canister',     apply: s => { s.oxygenCanisters += 1; } },
    { id: 'trust_start',     name: 'Pre-Mission Briefing',     cost: 60,  desc: 'Start with Trust 6',          apply: s => { s.tracks.trust = Math.max(s.tracks.trust, 6); } },
    { id: 'drill_start',     name: 'Accelerated Drill Prep',   cost: 60,  desc: 'Start with Drill 6',          apply: s => { s.tracks.drill = Math.max(s.tracks.drill, 6); } },
    { id: 'signal_dampener', name: 'Signal Dampener',           cost: 45,  desc: 'Start with Signal 3 (safer)', apply: s => { s.tracks.signal = 3; } },
    { id: 'streak_shield',   name: 'Momentum Buffer',           cost: 75,  desc: 'First streak break is forgiven (streak resets to 1 not 0)', apply: () => {} },
    { id: 'crisis_intel',    name: 'Predictive Analytics',      cost: 80,  desc: '+3s on all crisis timers',    apply: () => {} },
    { id: 'reinforced_glass', name: 'Reinforced Glass',         cost: 95,  desc: 'First hull breach each stage auto-repairs', apply: () => {} },
    { id: 'adrenaline_shots', name: 'Adrenaline Shots',         cost: 90,  desc: 'Crew actions 25% faster below 20% hull', apply: () => {} },
    { id: 'neural_link',      name: 'Neural Link',              cost: 100, desc: 'Manual overrides get +1s timer', apply: () => {} }
  ];

  function getAbyssalData() {
    return parseInt(localStorage.getItem(STORAGE_KEY_ABYSSAL_DATA) || '0', 10);
  }

  function addAbyssalData(amount) {
    const current = getAbyssalData();
    const next = Math.max(0, current + amount);
    localStorage.setItem(STORAGE_KEY_ABYSSAL_DATA, next.toString());
    return next;
  }

  function getPurchasedUpgrades() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY_UPGRADES)) || [];
    } catch {
      return [];
    }
  }

  function purchaseUpgrade(upgradeId) {
    const upgrade = META_UPGRADES.find(u => u.id === upgradeId);
    if (!upgrade) return { success: false, reason: 'Unknown upgrade.' };
    const purchased = getPurchasedUpgrades();
    if (purchased.includes(upgradeId)) return { success: false, reason: 'Already purchased.' };
    const data = getAbyssalData();
    if (data < upgrade.cost) return { success: false, reason: 'Insufficient Abyssal Data.' };
    addAbyssalData(-upgrade.cost);
    purchased.push(upgradeId);
    localStorage.setItem(STORAGE_KEY_UPGRADES, JSON.stringify(purchased));
    return { success: true };
  }

  function hasUpgrade(upgradeId) {
    return getPurchasedUpgrades().includes(upgradeId);
  }

  function applyMetaUpgrades(s) {
    const purchased = getPurchasedUpgrades();
    purchased.forEach(id => {
      const upgrade = META_UPGRADES.find(u => u.id === id);
      if (upgrade && upgrade.apply) upgrade.apply(s);
    });
  }

  function calculateAbyssalDataEarned() {
    // Earned at end of run based on performance
    let earned = 0;
    earned += state.stagesCompleted * 5;                          // 5 per stage
    earned += state.totalPerfectClears * 8;                       // 8 per perfect clear
    earned += state.highestStreak >= 5 ? 10 : 0;                 // 10 for streak ≥ 5
    earned += state.highestStreak >= 10 ? 15 : 0;                // +15 for streak ≥ 10
    earned += getAliveCrewCount() * 3;                            // 3 per surviving crew
    if (state.tracks.trust >= 8) earned += 10;                    // 10 for high trust
    if (state.tracks.drill >= 8) earned += 10;                    // 10 for high drill
    if (state.tracks.signal >= 8) earned += 10;                   // 10 for high signal
    if (state.stagesCompleted >= 3) earned += 5;                  // 5 bonus if survived 3+ stages
    if (state.stagesCompleted >= 6) earned += 20;                 // 20 bonus for campaign clear
    const flagKeys = Object.keys(state.flags);
    earned += Math.min(flagKeys.length, 10);                      // 1 per flag set (max 10)
    return earned;
  }

  function setFlag(key, value = true) {
    if (!state.flags) state.flags = {};
    state.flags[key] = value;
  }

  function getFlag(key) {
    if (!state.flags) return null;
    return state.flags[key] ?? null;
  }

  function hasFlag(key) {
    if (!state.flags) return false;
    return key in state.flags && !!state.flags[key];
  }

  // ---- Hidden Arc Trackers ----

  function modifyMutinyRisk(delta) {
    const old = state.mutinyRisk || 0;
    const next = clamp(old + delta, 0, 10);
    state.mutinyRisk = next;
    if (next !== old) {
      emitEvent('dz:stat-change', {
        stat: 'mutinyRisk',
        before: old,
        after: next,
        delta: next - old,
        source: 'mutiny'
      });
    }
    return next;
  }

  function getMutinyRisk() {
    return state.mutinyRisk || 0;
  }

  function setInfectedRole(role) {
    if (!role) {
      state.infectedRole = null;
      state.infectedRevealed = false;
      return;
    }
    if (!state.crew[role]) return;
    state.infectedRole = role;
  }

  function getInfectedRole() {
    return state.infectedRole || null;
  }

  function revealInfectedRole() {
    state.infectedRevealed = true;
  }

  function clearInfectedRole() {
    state.infectedRole = null;
    state.infectedRevealed = false;
  }

  function maybeAssignInfectedRole(chance = 0.18) {
    if (state.infectedRole) return state.infectedRole;
    if (Math.random() > chance) return null;

    const aliveRoles = Object.keys(state.crew).filter(role => state.crew[role] && state.crew[role].status !== 'dead');
    if (aliveRoles.length === 0) return null;
    const role = aliveRoles[Math.floor(Math.random() * aliveRoles.length)];
    state.infectedRole = role;
    return role;
  }

  // ---- Crew Relationships ----

  function modifyRelationship(role, delta) {
    if (!state.crewRelationships || !state.crewRelationships.hasOwnProperty(role)) return 0;
    state.crewRelationships[role] = clamp((state.crewRelationships[role] || 5) + delta, 0, 10);
    return state.crewRelationships[role];
  }

  function getRelationship(role) {
    if (!state.crewRelationships || !state.crewRelationships.hasOwnProperty(role)) return 5;
    return state.crewRelationships[role];
  }

  function getRelationships() {
    return { ...(state.crewRelationships || {}) };
  }

  function getRelationshipLabel(role) {
    const v = getRelationship(role);
    if (v >= 9) return 'Loyal';
    if (v >= 7) return 'Supportive';
    if (v >= 4) return 'Professional';
    if (v >= 2) return 'Wary';
    return 'Hostile';
  }

  // ---- Delayed Echo Queue ----

  function queueDelayedEcho(payload, source = 'unknown') {
    if (!payload) return null;

    const min = clamp(Math.floor(payload.minCrises ?? 2), 1, 8);
    const max = clamp(Math.floor(payload.maxCrises ?? Math.max(min, 4)), min, 12);
    const remainingCrises = min + Math.floor(Math.random() * (max - min + 1));

    const entry = {
      id: `echo_${Date.now()}_${Math.floor(Math.random() * 10000)}`,
      source,
      remainingCrises,
      payload: {
        label: payload.label || 'Deferred consequence',
        chip: payload.chip || null,
        log: payload.log || null,
        effects: payload.effects || null
      }
    };
    state.delayedEchoQueue.push(entry);
    return entry;
  }

  function tickDelayedEchoes() {
    state.delayedEchoQueue = (state.delayedEchoQueue || []).map(entry => ({
      ...entry,
      remainingCrises: Math.max(0, (entry.remainingCrises || 0) - 1)
    }));
  }

  function consumeReadyDelayedEchoes() {
    const ready = (state.delayedEchoQueue || []).filter(entry => (entry.remainingCrises || 0) <= 0);
    state.delayedEchoQueue = (state.delayedEchoQueue || []).filter(entry => (entry.remainingCrises || 0) > 0);
    return ready;
  }

  function getDelayedEchoQueue() {
    return (state.delayedEchoQueue || []).map(entry => ({
      ...entry,
      payload: { ...(entry.payload || {}) }
    }));
  }

  // ---- Run Timeline ----

  function addTimelineNode(node) {
    if (!node) return;
    const entry = {
      id: node.id || `tl_${Date.now()}_${Math.floor(Math.random() * 10000)}`,
      time: Date.now(),
      stage: state.stage,
      crisisIndex: state.crisisIndex,
      type: node.type || 'event',
      title: node.title || 'Event',
      detail: node.detail || '',
      tone: node.tone || 'neutral'
    };
    state.timelineNodes.push(entry);
    if (state.timelineNodes.length > 60) {
      state.timelineNodes.shift();
    }

    addBlackboxNode({
      id: `bb_${entry.id}`,
      type: entry.type,
      title: entry.title,
      detail: entry.detail,
      tone: entry.tone
    });
  }

  function getTimelineNodes() {
    return (state.timelineNodes || []).map(node => ({ ...node }));
  }

  function getBlackboxLog() {
    return (state.blackboxLog || []).map(node => ({
      ...node,
      snapshot: node.snapshot ? { ...node.snapshot, tracks: { ...(node.snapshot.tracks || {}) } } : null
    }));
  }

  function getPointOfNoReturnNodeId() {
    return state.pointOfNoReturnNodeId || null;
  }

  function consumeStageBreachAutoRepair(stage) {
    const key = String(stage || state.stage || 1);
    if (!state.stageBreachAutoRepaired) state.stageBreachAutoRepaired = {};
    if (state.stageBreachAutoRepaired[key]) return false;
    state.stageBreachAutoRepaired[key] = true;
    return true;
  }

  function getOverrideStats() {
    return { ...(state.overrideStats || {}) };
  }

  function recordOverrideStat(kind, success) {
    if (!state.overrideStats) {
      state.overrideStats = {
        holdSuccess: 0,
        holdFail: 0,
        keySequenceSuccess: 0,
        keySequenceFail: 0,
        gridSuccess: 0,
        gridFail: 0
      };
    }
    const key = `${kind}${success ? 'Success' : 'Fail'}`;
    if (!Object.prototype.hasOwnProperty.call(state.overrideStats, key)) {
      state.overrideStats[key] = 0;
    }
    state.overrideStats[key] += 1;
    return state.overrideStats[key];
  }

  // ---- Run Badges ----

  function setRunBadges(badges) {
    state.runBadges = Array.isArray(badges) ? badges.slice(0, 16) : [];
    return state.runBadges;
  }

  function getRunBadges() {
    return (state.runBadges || []).slice();
  }

  // ---- Weekly Mutator ----

  function applyWeeklyMutator(config) {
    if (!config || !config.enabled) {
      state.weeklyMutator = { enabled: false, weekKey: '', seed: '', modifiers: [] };
      return state.weeklyMutator;
    }

    const modifiers = Array.isArray(config.modifiers) ? config.modifiers : [];
    state.weeklyMutator = {
      enabled: true,
      weekKey: config.weekKey || '',
      seed: config.seed || '',
      modifiers: modifiers.map(mod => ({ ...mod }))
    };

    // Immediate mutator effects are applied once at run start.
    modifiers.forEach(mod => {
      const immediate = mod && mod.immediate ? mod.immediate : null;
      if (!immediate) return;

      if (typeof immediate.hull === 'number') modifyHull(immediate.hull);
      if (typeof immediate.power === 'number') modifyPower(immediate.power);
      if (typeof immediate.oxygen === 'number') modifyOxygen(immediate.oxygen);
      if (typeof immediate.repairKits === 'number') state.repairKits = Math.max(0, state.repairKits + immediate.repairKits);
      if (typeof immediate.medPacks === 'number') state.medPacks = Math.max(0, state.medPacks + immediate.medPacks);
      if (typeof immediate.oxygenCanisters === 'number') state.oxygenCanisters = Math.max(0, state.oxygenCanisters + immediate.oxygenCanisters);
      if (typeof immediate.mutinyRisk === 'number') modifyMutinyRisk(immediate.mutinyRisk);

      if (immediate.track) {
        if (typeof immediate.track.trust === 'number') modifyTrack('trust', immediate.track.trust);
        if (typeof immediate.track.drill === 'number') modifyTrack('drill', immediate.track.drill);
        if (typeof immediate.track.signal === 'number') modifyTrack('signal', immediate.track.signal);
      }
    });

    return state.weeklyMutator;
  }

  function getWeeklyMutator() {
    const wm = state.weeklyMutator || { enabled: false, weekKey: '', seed: '', modifiers: [] };
    return {
      enabled: !!wm.enabled,
      weekKey: wm.weekKey || '',
      seed: wm.seed || '',
      modifiers: Array.isArray(wm.modifiers) ? wm.modifiers.map(mod => ({ ...mod })) : []
    };
  }

  // ---- Event Log ----

  function addLogEntry(text, type = 'system') {
    state.eventLog.unshift({
      text,
      type,
      time: Date.now(),
      stage: state.stage,
      crisisIndex: state.crisisIndex
    });
    // Cap at 50 entries
    if (state.eventLog.length > 50) {
      state.eventLog.pop();
    }
  }

  // ---- Story Tracks ----

  function modifyTrack(track, delta) {
    if (!state.tracks.hasOwnProperty(track)) return;
    const oldVal = state.tracks[track];
    state.tracks[track] = clamp(state.tracks[track] + delta, 0, 10);
    const newVal = state.tracks[track];
    if (newVal !== oldVal) {
      emitEvent('dz:stat-change', {
        stat: track,
        before: oldVal,
        after: newVal,
        delta: newVal - oldVal,
        source: 'track'
      });
    }

    // Trust directly influences mutiny pressure and crew sentiment.
    if (track === 'trust' && delta !== 0) {
      const relDelta = delta > 0 ? 1 : -1;
      Object.keys(state.crewRelationships || {}).forEach(role => {
        state.crewRelationships[role] = clamp(state.crewRelationships[role] + relDelta, 0, 10);
      });

      if (delta < 0) {
        modifyMutinyRisk(Math.abs(delta));
      } else if (newVal >= 6) {
        modifyMutinyRisk(-1);
      }
    }

    // High signal slowly destabilises systems-officer rapport.
    if (track === 'signal' && delta > 0 && newVal >= 7) {
      modifyRelationship('systems', -1);
    }

    // Aggressive drill posture can stress the engineer relationship.
    if (track === 'drill' && delta > 0 && newVal >= 8) {
      modifyRelationship('engineer', -1);
    }

    // Record significant shifts
    if (Math.abs(newVal - oldVal) > 0 && (newVal <= 2 || newVal >= 8 || oldVal <= 2 || oldVal >= 8)) {
      state.trackHistory.push({
        track,
        from: oldVal,
        to: newVal,
        stage: state.stage,
        crisisIndex: state.crisisIndex,
        time: Date.now()
      });
    }
    return state.tracks[track];
  }

  function getTrack(track) {
    return state.tracks[track] ?? 5;
  }

  function getTracks() {
    return { ...state.tracks };
  }

  // ---- Compromised Zones ----

  function compromiseZone(zoneName, source, level = 1) {
    const existing = state.compromisedZones[zoneName];
    if (existing) {
      // Escalate: increase level, cap at 3
      existing.level = Math.min(3, existing.level + level);
      existing.source = source;
      existing.label = existing.level >= 2 ? 'SEVERELY COMPROMISED' : 'COMPROMISED';
    } else {
      state.compromisedZones[zoneName] = {
        level,
        label: level >= 2 ? 'SEVERELY COMPROMISED' : 'COMPROMISED',
        source
      };
    }
    return state.compromisedZones[zoneName];
  }

  function isZoneCompromised(zoneName) {
    return !!state.compromisedZones[zoneName];
  }

  function getZoneCompromise(zoneName) {
    return state.compromisedZones[zoneName] || null;
  }

  function getCompromisedZones() {
    return { ...state.compromisedZones };
  }

  function clearCompromisedZone(zoneName) {
    if (state.compromisedZones[zoneName]) {
      delete state.compromisedZones[zoneName];
    }
  }

  // ---- Scheduled Crises ----

  function scheduleCrisis(crisisTypeId, stagesFromNow, severity, source, description) {
    state.scheduledCrises.push({
      crisisTypeId,
      stagesFromNow,
      severity: severity || null,  // null = use normal severity selection
      source,
      description: description || null
    });
  }

  function tickScheduledCrises() {
    // Called at end of each stage — decrement stagesFromNow
    state.scheduledCrises = state.scheduledCrises.map(sc => ({
      ...sc,
      stagesFromNow: sc.stagesFromNow - 1
    }));
  }

  function getReadyScheduledCrises() {
    // Return crises that should trigger this stage (stagesFromNow <= 0)
    return state.scheduledCrises.filter(sc => sc.stagesFromNow <= 0);
  }

  function removeScheduledCrisis(index) {
    state.scheduledCrises.splice(index, 1);
  }

  function consumeReadyScheduledCrises() {
    const ready = state.scheduledCrises.filter(sc => sc.stagesFromNow <= 0);
    state.scheduledCrises = state.scheduledCrises.filter(sc => sc.stagesFromNow > 0);
    return ready;
  }

  // ---- Locked Crew ----

  function lockCrew(role, turns, reason) {
    state.lockedCrew[role] = { turnsRemaining: turns, reason };
  }

  function isCrewLocked(role) {
    return !!state.lockedCrew[role] && state.lockedCrew[role].turnsRemaining > 0;
  }

  function getCrewLockReason(role) {
    if (state.lockedCrew[role]) return state.lockedCrew[role].reason;
    return null;
  }

  function tickLockedCrew() {
    // Called each stage completion (or each crisis if preferred)
    for (const role of Object.keys(state.lockedCrew)) {
      state.lockedCrew[role].turnsRemaining--;
      if (state.lockedCrew[role].turnsRemaining <= 0) {
        delete state.lockedCrew[role];
      }
    }
  }

  function tickLockedCrewPerCrisis() {
    // Called each crisis resolution — for crew locked for N crises
    for (const role of Object.keys(state.lockedCrew)) {
      state.lockedCrew[role].turnsRemaining--;
      if (state.lockedCrew[role].turnsRemaining <= 0) {
        const name = state.crew[role] ? state.crew[role].name : role;
        addLogEntry(`${name} is back on duty.`, 'crew');
        delete state.lockedCrew[role];
      }
    }
  }

  // ---- Momentum / Streak ----

  function incrementCrisisStreak() {
    state.crisisStreak++;
    if (state.crisisStreak > state.highestStreak) {
      state.highestStreak = state.crisisStreak;
    }
    return state.crisisStreak;
  }

  function resetCrisisStreak() {
    state.crisisStreak = 0;
    return state.crisisStreak;
  }

  // ---- Crisis Memory ----

  function getRecentCrises() {
    return state.recentCrises.slice();
  }

  // ---- Expose ----

  return {
    // Constants
    ZONES,
    CREW_ROLES,
    SEVERITY_LEVELS,
    SEVERITY_TIMERS,
    SEVERITY_DAMAGE,

    // Core
    init,
    get,
    isGameOver,

    // Resources
    modifyHull,
    modifyPower,
    modifyOxygen,
    useRepairKit,
    useMedPack,
    useOxygenCanister,

    // Crew
    injureCrew,
    killCrew,
    healCrew,
    healAllInjured,
    getActiveCrew,
    getAliveCrewCount,
    getCrewStatus,
    addCrewUpgrade,
    crewHasUpgrade,

    // Crisis
    setActiveCrisis,
    clearActiveCrisis,
    setSecondaryCrisis,
    clearSecondaryCrisis,

    // Progression
    advanceCrisisIndex,
    recordCrisisCleared,
    recordCrisisSkipped,
    completeStage,
    checkPerfectClear,
    checkSecretScenarios,
    incrementCrisisStreak,
    resetCrisisStreak,

    // Game Over & Scoring
    triggerGameOver,
    calculateScore,
    calculateGrade,

    // Persistence
    saveRun,
    getLeaderboard,
    getTotalRuns,
    unlockPermanentBuff,

    // Flags
    setFlag,
    getFlag,
    hasFlag,
    modifyMutinyRisk,
    getMutinyRisk,
    setInfectedRole,
    getInfectedRole,
    revealInfectedRole,
    clearInfectedRole,
    maybeAssignInfectedRole,
    modifyRelationship,
    getRelationship,
    getRelationships,
    getRelationshipLabel,
    queueDelayedEcho,
    tickDelayedEchoes,
    consumeReadyDelayedEchoes,
    getDelayedEchoQueue,
    addTimelineNode,
    getTimelineNodes,
    getBlackboxLog,
    getPointOfNoReturnNodeId,
    consumeStageBreachAutoRepair,
    getOverrideStats,
    recordOverrideStat,
    setRunBadges,
    getRunBadges,
    applyWeeklyMutator,
    getWeeklyMutator,

    // Log
    addLogEntry,

    // Story Tracks (Phase 2)
    modifyTrack,
    getTrack,
    getTracks,

    // Compromised Zones (Phase 2)
    compromiseZone,
    isZoneCompromised,
    getZoneCompromise,
    getCompromisedZones,
    clearCompromisedZone,

    // Scheduled Crises (Phase 2)
    scheduleCrisis,
    tickScheduledCrises,
    getReadyScheduledCrises,
    removeScheduledCrisis,
    consumeReadyScheduledCrises,

    // Locked Crew (Phase 2)
    lockCrew,
    isCrewLocked,
    getCrewLockReason,
    tickLockedCrew,
    tickLockedCrewPerCrisis,

    // Crisis memory
    getRecentCrises,

    // Meta Progression (Phase 3)
    META_UPGRADES,
    getAbyssalData,
    addAbyssalData,
    getPurchasedUpgrades,
    purchaseUpgrade,
    hasUpgrade,
    applyMetaUpgrades,
    calculateAbyssalDataEarned
  };
})();

export default GameState;

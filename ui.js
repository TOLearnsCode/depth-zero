// ============================================================
// DEPTH ZERO — ui.js
// All DOM rendering, game loop, animations, audio, keyboard
// ============================================================

import GameState from './gameState.js';
import CrisisEngine from './crisisEngine.js';

const UI = (() => {

  // ---- DOM References ----
  let els = {};
  let timerInterval = null;
  let passiveDrainInterval = null;
  let flickerTimeout = null;
  let sonarCtx = null;
  let gameLoopActive = false;
  let pendingSecretScenario = null;
  let crisisQueue = [];
  let awaitingNextCrisis = false;
  let stageTransition = false;
  let idleChatterInterval = null;
  let ambientLogInterval = null;
  let downtimeActive = false;
  let pendingDeathScene = null;
  let consequenceChips = [];
  let consequenceCleanupTimeout = null;
  let crewOverlayRole = 'engineer';
  let crewOverlayDialogue = '';
  let downtimeInteractionUsed = false;
  let downtimeTimers = [];
  let weeklyMutatorEnabled = localStorage.getItem('depthzero_weekly_mutator_enabled') === 'true';
  let activeHoldGate = null;
  let activeOverrideMiniGame = null;
  let timerPaused = false;
  let timerPauseReason = '';
  let activeCountdownRemaining = 0;
  let activeCountdownTotal = 0;
  let shakeRaf = null;
  let shakeState = { active: false, intensity: 0, overlap: 1, endAt: 0 };
  let stageMapNodes = [];
  let pendingStageNodeSelection = false;
  let selectedStageNode = null;
  let stageSeedPayload = null;
  let bufferedDirectedPayload = null;
  let directorBufferInFlight = false;
  let mapNodeSelectionInFlight = false;
  let directorStageToken = 0;
  let deathReportToken = 0;
  let blackboxTypeTimer = null;
  let logTypingTimeout = null;
  let downtimeDialogueToken = 0;
  let storyScenarioToken = 0;
  let audioNodes = {
    master: null,
    humOsc: [],
    humGain: null,
    breathOsc: null,
    breathGain: null,
    sonarIntervalId: null,
      sonarIntervalMs: 0
  };
  const director = new CrisisEngine.Director();

  const WEEKLY_MODIFIER_POOL = [
    {
      id: 'storm_front',
      name: 'Storm Front',
      desc: 'All crises run tighter and harsher.',
      immediate: {}
    },
    {
      id: 'thin_air',
      name: 'Thin Air',
      desc: 'Lower starting oxygen; life-support windows collapse faster.',
      immediate: { oxygen: -12 }
    },
    {
      id: 'discipline_drift',
      name: 'Discipline Drift',
      desc: 'Trust starts lower and mutiny pressure rises earlier.',
      immediate: { track: { trust: -1 }, mutinyRisk: 1 }
    },
    {
      id: 'echo_lure',
      name: 'Echo Lure',
      desc: 'Signal-facing crises become more dangerous.',
      immediate: { track: { signal: 1 } }
    },
    {
      id: 'salvage_cache',
      name: 'Salvage Cache',
      desc: 'Start with one extra repair kit and med pack.',
      immediate: { repairKits: 1, medPacks: 1 }
    },
    {
      id: 'volatile_grid',
      name: 'Volatile Grid',
      desc: 'Engine-bay incidents drain extra power.',
      immediate: { power: -6 }
    }
  ];

  const RUN_BADGE_RULES = [
    { id: 'command_surgeon', name: 'COMMAND SURGEON', check: (s) => s.totalPerfectClears >= 5 },
    { id: 'iron_chain', name: 'IRON CHAIN', check: (s) => s.highestStreak >= 8 },
    { id: 'four_voices', name: 'FOUR VOICES HOME', check: () => GameState.getAliveCrewCount() === 4 },
    { id: 'hull_keeper', name: 'HULL KEEPER', check: (s) => s.hull >= 70 },
    { id: 'last_millimeter', name: 'LAST MILLIMETER', check: (s) => s.hull > 0 && s.hull <= 5 },
    { id: 'iron_fist', name: 'IRON FIST', check: () => GameState.hasFlag('mutiny_crushed') },
    { id: 'crew_broker', name: 'CREW BROKER', check: () => GameState.hasFlag('mutiny_succeeded_partially') },
    { id: 'inquisitor', name: 'INQUISITOR', check: () => GameState.hasFlag('impostor_purged_correctly') },
    { id: 'paranoid_cost', name: 'PARANOID COST', check: () => GameState.hasFlag('impostor_wrong_purge') },
    { id: 'abyssal_listener', name: 'ABYSSAL LISTENER', check: () => GameState.getTrack('signal') >= 8 || GameState.hasFlag('signal_embraced') },
    { id: 'weekly_survivor', name: 'WEEKLY SURVIVOR', check: () => {
      const wm = GameState.getWeeklyMutator();
      return !!(wm && wm.enabled);
    } }
  ];

  // ---- Stage Transition Narratives (Section 5) ----

  const STAGE_TRANSITIONS = {
    1: {
      subtitle: 'Day 291. Depth: 11,000m.',
      lines: [
        'The station hums. Systems nominal.',
        'Hadal-6 was built for this depth. Designed to endure.',
        'But something about the silence down here feels... expectant.',
        'As if the ocean is waiting to see what you do next.'
      ]
    },
    2: {
      subtitle: 'The station is testing you.',
      lines: [
        'The easy problems are behind you.',
        'Every system that can fail quietly already has.',
        'Now come the ones that announce themselves.',
        'Kimura says the signal changed frequency again last night.',
        'Nobody asked what that means.'
      ]
    },
    3: {
      subtitle: 'Deeper than protocol.',
      lines: [
        'Surface hasn\'t responded in 18 hours.',
        'That\'s within normal variance. Probably.',
        'The drill array is pulling samples from strata that shouldn\'t exist.',
        'Chen says the geology doesn\'t match any known formation.',
        'Okafor found tissue in the water filters. Not from any crew member.'
      ]
    },
    4: {
      subtitle: 'The station remembers.',
      lines: [
        'Day 288 keeps coming up in conversation.',
        'Kimura decoded something that night. She won\'t say what.',
        'Vasquez received a secondary mission brief before deployment.',
        'She hasn\'t opened it. She says she doesn\'t need to.',
        'The drill reached something two hours ago. It stopped on its own.'
      ]
    },
    5: {
      subtitle: 'There is no surface anymore.',
      lines: [
        'Comms have been dead for three days.',
        'Not degraded. Not jammed. Dead.',
        'The station\'s automation is making decisions without crew input.',
        'Small things. Pressure adjustments. Power reroutes.',
        'Kimura says the signal isn\'t coming from below anymore.',
        'It\'s coming from inside the station.'
      ]
    },
    6: {
      subtitle: 'Whatever Hadal-6 was built to find — it found you first.',
      lines: [
        'The drill array activated on its own at 03:00.',
        'It drilled 400 metres deeper than its rated maximum.',
        'Then it stopped. And something answered.',
        'The hull is flexing in patterns that match the signal.',
        'Okafor says the tissue samples are growing.',
        'You are not leaving this depth. Make it count.'
      ]
    }
  };

  // ---- Ambient Atmospheric Lines (Section 5) ----

  const AMBIENT_LINES = [
    { text: 'The hull groans. Just thermal expansion. Probably.', type: 'system' },
    { text: 'Sonar returns an echo from below. Then silence.', type: 'system' },
    { text: 'The lights in Corridor 7 flicker. No one is in Corridor 7.', type: 'system' },
    { text: 'Water pressure readings fluctuate briefly. 1,100 atmospheres. 1,103. 1,100.', type: 'system' },
    { text: 'A low vibration passes through the station. Like something brushed against the hull.', type: 'system' },
    { text: 'The drill array twitches. A micro-adjustment. The logs show no command was issued.', type: 'warning' },
    { text: 'Temperature in the specimen lab dropped 2 degrees. No mechanical cause found.', type: 'system' },
    { text: 'External cameras show nothing. Just black water. But the black feels closer today.', type: 'system' },
    { text: 'The station\'s AI logged an anomaly at 03:17. The entry was then deleted. By the AI.', type: 'warning' },
    { text: 'A faint tapping sound from the lower hull. Rhythmic. Then it stops.', type: 'system' },
    { text: 'Barometric readings inside the station shifted. As if something exhaled.', type: 'system' },
    { text: 'The emergency beacon activated for 0.3 seconds. No crew member triggered it.', type: 'warning' },
    { text: 'Sediment samples from the drill show crystalline structures. They weren\'t there yesterday.', type: 'system' },
    { text: 'The station drifted 2 metres starboard. Autopilot corrected. No current detected.', type: 'system' },
    { text: 'Kimura\'s console displayed a string of characters no one can identify. Then cleared itself.', type: 'warning' }
  ];

  // ---- Reactive Dialogue System ----
  const REACTIVE_DIALOGUE = {
    lowTrust: [
      'VASQUEZ: "Crew morale is not a resource you can keep spending."',
      'OKAFOR: "They follow your orders, but they do not trust your intent anymore."',
      'CHEN: "People are hesitating on your calls. That delay is going to kill someone."'
    ],
    highTrust: [
      'OKAFOR: "They\'re tired, but they still believe in your calls."',
      'CHEN: "Crew is aligned. Keep the tempo, we can survive this."',
      'VASQUEZ: "Orders are clean. Team confidence is holding."'
    ],
    highSignal: [
      'KIMURA: "Signal harmonics just synced with our internal clocks. That is not possible."',
      'KIMURA: "I hear tone patterns even when comms are muted. It\'s inside the station now."',
      'OKAFOR: "Several crew report hearing whispers through suit comms. No external source detected."'
    ],
    highDrill: [
      'CHEN: "We are past rated limits. The drill can keep going, the station probably can\'t."',
      'VASQUEZ: "Mission pressure is overriding safety calls. That trend is dangerous."',
      'KIMURA: "Yield is excellent. Structural margins are not."'
    ],
    unresponsive: [
      'KIMURA: "Automation injected an unlogged command. We are not alone at this console."',
      'VASQUEZ: "Bulkhead controls moved before anyone touched them."',
      'CHEN: "I\'m seeing phantom tool activations in Engineering."'
    ],
    crisisStart: [
      'CHEN: "Clock is running. Pick a lane."',
      'VASQUEZ: "No second guesses. Decide."',
      'OKAFOR: "Fast decisions, careful execution."'
    ],
    injured: [
      'OKAFOR: "Injuries are compounding. We cannot absorb many more like that."',
      'VASQUEZ: "That loss of capacity changes every future response window."',
      'CHEN: "We just lost redundancy. Every crisis gets harder from here."'
    ],
    streak: [
      'KIMURA: "Response chain stable. Keep this rhythm."',
      'VASQUEZ: "That\'s two clean responses. Maintain pressure."',
      'CHEN: "We\'re in sync. Don\'t break it."'
    ]
  };

  const CREW_INTERACTION_LINES = {
    engineer: {
      high: [
        'CHEN: "You trust me with the hard calls. I notice."',
        'CHEN: "Keep giving me clean priorities and I\'ll keep this place together."'
      ],
      neutral: [
        'CHEN: "Say what needs doing. I\'ll do it."',
        'CHEN: "I can work with this, as long as the rules stay clear."'
      ],
      low: [
        'CHEN: "You keep spending people like spare parts."',
        'CHEN: "I\'ll follow orders. Doesn\'t mean I agree with them."'
      ]
    },
    medic: {
      high: [
        'OKAFOR: "They still listen because you still sound human."',
        'OKAFOR: "Protect them first and they\'ll carry you through the worst of this."'
      ],
      neutral: [
        'OKAFOR: "I need triage priorities early, not after the alarms."',
        'OKAFOR: "I can keep morale from collapsing, but not forever."'
      ],
      low: [
        'OKAFOR: "You ask for trust while making us disposable."',
        'OKAFOR: "Don\'t call it necessary if it was avoidable."'
      ]
    },
    security: {
      high: [
        'VASQUEZ: "Command is cleaner when we\'re aligned."',
        'VASQUEZ: "You decide fast. I can work with that."'
      ],
      neutral: [
        'VASQUEZ: "Give me a boundary and I\'ll hold it."',
        'VASQUEZ: "I need clear rules of engagement. Nothing more."'
      ],
      low: [
        'VASQUEZ: "Crew discipline is cracking because command keeps moving the line."',
        'VASQUEZ: "I can enforce orders. I can\'t enforce faith."'
      ]
    },
    systems: {
      high: [
        'KIMURA: "Your calls still match the data. That matters."',
        'KIMURA: "We can keep control if we stay synchronized."'
      ],
      neutral: [
        'KIMURA: "The system is noisy. We can still model it."',
        'KIMURA: "I need better telemetry and fewer surprises."'
      ],
      low: [
        'KIMURA: "You call it noise. I call it pattern. You never listen."',
        'KIMURA: "I can predict failures. I can\'t predict command anymore."'
      ]
    }
  };

  const DOWNTIME_MICRO_EVENTS = [
    {
      id: 'morale_pulse',
      name: 'Morale Pulse Check',
      narrative: [
        'Downtime window: crew morale check available.',
        'Okafor requests ten minutes for a structured debrief.',
        '',
        'How do you use the window?'
      ],
      choices: [
        { label: 'Talk to Okafor about morale', effects: { relationship: { medic: 1 }, track: { trust: 1 }, mutinyRisk: -1 }, text: 'Morale debrief reduced visible stress in the crew.' },
        { label: 'Review anomaly logs with Kimura', effects: { relationship: { systems: 1 }, track: { signal: 1 } }, text: 'Kimura flagged a repeat pattern in comm distortion logs.' },
        { label: 'Inspect drill load with Chen', effects: { relationship: { engineer: 1 }, track: { drill: 1 } }, text: 'Chen adjusted drill cadence for better structural stability.' }
      ]
    },
    {
      id: 'fracture_whispers',
      condition: (s) => s.tracks && s.tracks.trust <= 3,
      name: 'Crew Whisper Channel',
      narrative: [
        'Security captures encrypted crew chatter.',
        'Key phrases: "failsafe", "alternate chain", "if AI escalates".',
        '',
        'How do you respond?'
      ],
      choices: [
        { label: 'Invite open concerns', effects: { track: { trust: 1 }, mutinyRisk: -1, relationship: { medic: 1 } }, text: 'Open floor reduced whisper traffic for now.' },
        { label: 'Audit all crew comms', effects: { track: { trust: -1 }, mutinyRisk: 1, relationship: { security: 1, medic: -1 } }, text: 'Comms were locked down. Silence followed, not trust.' },
        { label: 'Ignore and monitor silently', effects: { track: { signal: 1 }, mutinyRisk: 1 }, text: 'You monitored passively. The whisper channel did not close.' }
      ]
    },
    {
      id: 'signal_fugue',
      condition: (s) => s.tracks && s.tracks.signal >= 7,
      name: 'Signal Fugue',
      narrative: [
        'Kimura reports synchronized dreams across two departments.',
        'Audio logs contain voices that match no crew profile.',
        '',
        'Select immediate doctrine:'
      ],
      choices: [
        { label: 'Ground the crew in routine', effects: { track: { trust: 1, signal: -1 }, relationship: { medic: 1 } }, text: 'Routine drills reduced panic and dampened signal bleedthrough.' },
        { label: 'Record and decode the voices', effects: { track: { signal: 1, drill: 1 }, relationship: { systems: 1 } }, text: 'Decoded fragments suggest internal command mimicry.' },
        { label: 'Route it into deep storage', effects: { track: { drill: 1 }, relationship: { engineer: 1 }, schedule: { crisisTypeId: 'signal_jamming', stagesFromNow: 1, severity: 'Serious', description: 'Stored anomaly packet reactivated in relay cache.' } }, text: 'Data archived. Latent risk moved forward.' }
      ]
    }
  ];

  const DOWNTIME_REACTIVE_LINES = [
    {
      when: (s) => GameState.hasFlag('reactor_heat_vented'),
      text: 'CHEN: "Engine Bay still smells like burnt insulation. Nobody forgot who ordered that vent."',
      type: 'crew'
    },
    {
      when: (s) => GameState.hasFlag('drill_bay_abandoned'),
      text: 'VASQUEZ: "Drill Bay is gone. Every corridor echoes differently now."',
      type: 'crew'
    },
    {
      when: (s) => s.tracks && s.tracks.trust <= 3,
      text: 'OKAFOR: "They keep asking if command has a backup if you fail us."',
      type: 'crew'
    },
    {
      when: (s) => s.tracks && s.tracks.signal >= 7,
      text: 'KIMURA: "Comms static now carries harmonic intervals. That is deliberate."',
      type: 'crew'
    },
    {
      when: (s) => GameState.getMutinyRisk() >= 4,
      text: 'VASQUEZ: "Security logged crew in restricted command corridors. No one admits it."',
      type: 'warning'
    },
    {
      when: (s) => !!GameState.getInfectedRole(),
      text: 'Medical telemetry desynchronized briefly from crew biometrics, then corrected itself.',
      type: 'warning'
    }
  ];

  // ---- Initialise ----

  function init() {
    cacheElements();
    bindEvents();
    initAudio();
    showTitleScreen();
  }

  function cacheElements() {
    els = {
      // Screens
      titleScreen: document.getElementById('title-screen'),
      gameScreen: document.getElementById('game-screen'),
      gameOverScreen: document.getElementById('game-over-screen'),
      secretScreen: document.getElementById('secret-screen'),

      // Station status
      statusPanel: document.getElementById('status-panel'),
      hullValue: document.getElementById('hull-value'),
      hullBar: document.getElementById('hull-bar'),
      powerValue: document.getElementById('power-value'),
      powerBar: document.getElementById('power-bar'),
      oxygenValue: document.getElementById('oxygen-value'),
      oxygenBar: document.getElementById('oxygen-bar'),
      depthValue: document.getElementById('depth-value'),
      stageValue: document.getElementById('stage-value'),
      crisisCount: document.getElementById('crisis-count'),
      streakValue: document.getElementById('streak-value'),
      consequenceStrip: document.getElementById('consequence-strip'),

      // Crisis panel
      crisisPanel: document.getElementById('crisis-panel'),
      crisisName: document.getElementById('crisis-name'),
      crisisZone: document.getElementById('crisis-zone'),
      crisisSeverity: document.getElementById('crisis-severity'),
      crisisDesc: document.getElementById('crisis-desc'),
      crisisForecast: document.getElementById('crisis-forecast'),
      crisisComplication: document.getElementById('crisis-complication'),
      crisisTimer: document.getElementById('crisis-timer'),
      crisisTimerBar: document.getElementById('crisis-timer-bar'),
      crisisTimerBarFull: document.getElementById('crisis-timer-bar-full'),

      // Crew panel
      crewPanel: document.getElementById('crew-panel'),
      crewList: document.getElementById('crew-list'),
      crewOpenBtn: document.getElementById('crew-open-btn'),

      // Supplies panel
      repairKits: document.getElementById('repair-kits'),
      medPacks: document.getElementById('med-packs'),
      oxygenCanisters: document.getElementById('oxygen-canisters'),

      // Action panel
      actionPanel: document.getElementById('action-panel'),
      actionButtons: document.getElementById('action-buttons'),

      // Event log
      eventLog: document.getElementById('event-log'),

      // Game over
      goReason: document.getElementById('go-reason'),
      goStages: document.getElementById('go-stages'),
      goCrises: document.getElementById('go-crises'),
      goHull: document.getElementById('go-hull'),
      goCrew: document.getElementById('go-crew'),
      goPerfect: document.getElementById('go-perfect'),
      goStreak: document.getElementById('go-streak'),
      goScore: document.getElementById('go-score'),
      goGrade: document.getElementById('go-grade'),
      goLeaderboard: document.getElementById('go-leaderboard'),
      goEulogy: document.getElementById('go-eulogy'),
      goRestartBtn: document.getElementById('go-restart'),
      goTitleBtn: document.getElementById('go-title'),
      goMetaGains: document.getElementById('go-meta-gains'),
      goAbyssalEarned: document.getElementById('go-abyssal-earned'),
      goAbyssalBreakdown: document.getElementById('go-abyssal-breakdown'),
      goAbyssalTotal: document.getElementById('go-abyssal-total'),
      goBadges: document.getElementById('go-badges'),
      goTimeline: document.getElementById('go-timeline'),
      blackboxReport: document.getElementById('blackbox-report'),
      goShareCard: document.getElementById('go-share-card'),
      goShareOutput: document.getElementById('go-share-output'),

      // Title
      titleStartBtn: document.getElementById('title-start'),
      titleLeaderboard: document.getElementById('title-leaderboard'),
      fileZeroBtn: document.getElementById('file-zero-btn'),
      weeklyMutatorToggle: document.getElementById('weekly-mutator-toggle'),
      weeklyMutatorSeed: document.getElementById('weekly-mutator-seed'),
      weeklyMutatorList: document.getElementById('weekly-mutator-list'),
      abyssalBalance: document.getElementById('abyssal-balance'),
      upgradeHubBtn: document.getElementById('upgrade-hub-btn'),
      upgradeHub: document.getElementById('upgrade-hub'),
      hubAbyssalBalance: document.getElementById('hub-abyssal-balance'),
      hubUpgradesList: document.getElementById('hub-upgrades-list'),
      hubCloseBtn: document.getElementById('hub-close-btn'),

      // Secret screen
      secretTitle: document.getElementById('secret-title'),
      secretNarrative: document.getElementById('secret-narrative'),
      secretChoices: document.getElementById('secret-choices'),

      // Rewards overlay
      rewardsOverlay: document.getElementById('rewards-overlay'),
      rewardsList: document.getElementById('rewards-list'),
      rewardsContinue: document.getElementById('rewards-continue'),

      // Stage transition
      stageOverlay: document.getElementById('stage-overlay'),
      stageNumber: document.getElementById('stage-overlay-number'),
      stageNarrative: document.getElementById('stage-narrative'),
      stageContinueBtn: document.getElementById('stage-continue'),

      // Death scene
      deathOverlay: document.getElementById('death-overlay'),
      deathName: document.getElementById('death-name'),
      deathRole: document.getElementById('death-role'),
      deathNarrative: document.getElementById('death-narrative'),
      deathTrait: document.getElementById('death-trait'),
      deathContinueBtn: document.getElementById('death-continue'),

      // Map overlay
      mapOpenBtn: document.getElementById('map-open-btn'),
      mapOverlay: document.getElementById('map-overlay'),
      mapCloseBtn: document.getElementById('map-close-btn'),
      mapZonesList: document.getElementById('map-zones-list'),
      mapAiNodes: document.getElementById('map-ai-nodes'),
      mapHealSelect: document.getElementById('map-heal-select'),
      mapTaskHeal: document.getElementById('map-task-heal'),
      mapTaskHull: document.getElementById('map-task-hull'),
      mapZoneSelect: document.getElementById('map-zone-select'),
      mapTaskZone: document.getElementById('map-task-zone'),

      // Crew interaction overlay
      crewOverlay: document.getElementById('crew-overlay'),
      crewOverlayClose: document.getElementById('crew-overlay-close'),
      crewTabs: document.getElementById('crew-tabs'),
      crewDetailName: document.getElementById('crew-detail-name'),
      crewDetailRole: document.getElementById('crew-detail-role'),
      crewDetailPersonality: document.getElementById('crew-detail-personality'),
      crewDetailHealth: document.getElementById('crew-detail-health'),
      crewRelPips: document.getElementById('crew-rel-pips'),
      crewRelValue: document.getElementById('crew-rel-value'),
      crewRelLabel: document.getElementById('crew-rel-label'),
      crewDialoguePreview: document.getElementById('crew-dialogue-preview'),
      crewInteractions: document.getElementById('crew-interactions'),

      // Screen container
      screenFlicker: document.getElementById('screen-flicker'),
      sonarPing: document.getElementById('sonar-ping'),
      floatingLayer: document.getElementById('floating-layer'),

      // Manual override overlay
      overrideOverlay: document.getElementById('override-overlay'),
      overrideTitle: document.getElementById('override-title'),
      overrideSubtitle: document.getElementById('override-subtitle'),
      overrideSequence: document.getElementById('override-sequence'),
      overrideTimer: document.getElementById('override-timer'),
      overrideGrid: document.getElementById('override-grid')
    };
  }

  function bindEvents() {
    // Title
    els.titleStartBtn.addEventListener('click', startNewRun);
    if (els.fileZeroBtn) {
      els.fileZeroBtn.addEventListener('click', showFileZero);
    }
    if (els.weeklyMutatorToggle) {
      els.weeklyMutatorToggle.addEventListener('click', () => {
        weeklyMutatorEnabled = !weeklyMutatorEnabled;
        localStorage.setItem('depthzero_weekly_mutator_enabled', weeklyMutatorEnabled ? 'true' : 'false');
        renderWeeklyMutatorPreview();
      });
    }

    // Upgrade Hub
    if (els.upgradeHubBtn) {
      els.upgradeHubBtn.addEventListener('click', () => {
        renderUpgradeHub();
        els.upgradeHub.classList.remove('hidden');
      });
    }
    if (els.hubCloseBtn) {
      els.hubCloseBtn.addEventListener('click', () => {
        els.upgradeHub.classList.add('hidden');
      });
    }

    // Game over restart / quick restart
    if (els.goRestartBtn) {
      els.goRestartBtn.addEventListener('click', () => {
        startNewRun();
      });
    }

    if (els.goTitleBtn) {
      els.goTitleBtn.addEventListener('click', () => {
        showTitleScreen();
      });
    }
    if (els.goShareCard) {
      els.goShareCard.addEventListener('click', () => {
        shareFinalLogCard();
      });
    }

    // Rewards continue
    els.rewardsContinue.addEventListener('click', () => {
      els.rewardsOverlay.classList.add('hidden');
      els.rewardsOverlay.classList.remove('perfect-clear-active');
      proceedAfterCrisis();
    });

    // Stage continue
    els.stageContinueBtn.addEventListener('click', () => {
      continueFromStageOverlay();
    });

    // Death continue
    if (els.deathContinueBtn) {
      els.deathContinueBtn.addEventListener('click', () => {
        els.deathOverlay.classList.add('hidden');
        pendingDeathScene = null;
        resumeAfterDeath();
      });
    }

    if (els.crewOpenBtn) {
      els.crewOpenBtn.addEventListener('click', () => {
        openCrewOverlay();
      });
    }
    if (els.crewOverlayClose) {
      els.crewOverlayClose.addEventListener('click', () => {
        closeCrewOverlay();
      });
    }

    if (els.mapOpenBtn) {
      els.mapOpenBtn.addEventListener('click', openMapOverlay);
    }
    if (els.mapCloseBtn) {
      els.mapCloseBtn.addEventListener('click', closeMapOverlay);
    }
    if (els.mapOverlay) {
      els.mapOverlay.addEventListener('click', (e) => {
        if (e.target === els.mapOverlay) {
          closeMapOverlay();
        }
      });
    }

    // Map tasks
    if (els.mapTaskHeal) els.mapTaskHeal.addEventListener('click', handleMapHeal);
    if (els.mapTaskHull) els.mapTaskHull.addEventListener('click', handleMapHull);
    if (els.mapTaskZone) els.mapTaskZone.addEventListener('click', handleMapZoneRestore);

    // Keyboard shortcuts
    document.addEventListener('keydown', handleKeydown);
    document.addEventListener('keyup', handleKeyup);
    document.addEventListener('click', handleGlobalActionClick, true);
    window.addEventListener('dz:stat-change', handleStatChangeEvent);
  }

  function handleGlobalActionClick(e) {
    const target = e.target && e.target.closest ? e.target.closest('button, [data-action], [data-node-id]') : null;
    if (!target) return;
    // Prevent default button/form behavior across gameplay interactions.
    e.preventDefault();
  }

  function handleKeydown(e) {
    const keyLower = String(e.key || '').toLowerCase();
    const isMetaReload = (e.ctrlKey || e.metaKey) && keyLower === 'r';
    if (isMetaReload && (gameLoopActive || GameState.isGameOver() || !els.gameOverScreen.classList.contains('hidden'))) {
      e.preventDefault();
      return;
    }

    if (activeOverrideMiniGame) {
      handleOverrideKeydown(e);
      return;
    }

    if (els.crewOverlay && !els.crewOverlay.classList.contains('hidden')) {
      const key = e.key.toLowerCase();
      if (key === 'escape') {
        e.preventDefault();
        closeCrewOverlay();
        return;
      }
      const roleHotkeys = { e: 'engineer', m: 'medic', v: 'security', k: 'systems', '1': 'engineer', '2': 'medic', '3': 'security', '4': 'systems' };
      if (roleHotkeys[key]) {
        e.preventDefault();
        crewOverlayRole = roleHotkeys[key];
        renderCrewOverlay();
        return;
      }
    }

    if (els.mapOverlay && !els.mapOverlay.classList.contains('hidden')) {
      if (e.key === 'Escape' || e.key === 'm' || e.key === 'M') {
        e.preventDefault();
        closeMapOverlay();
      } else if (['1', '2', '3', '4', ' ', 'Enter'].includes(e.key)) {
        e.preventDefault();
      }
      return;
    }

    const s = GameState.get();

    if (!gameLoopActive) {
      // Close upgrade hub on Escape
      if (e.key === 'Escape' && els.upgradeHub && !els.upgradeHub.classList.contains('hidden')) {
        e.preventDefault();
        els.upgradeHub.classList.add('hidden');
        return;
      }
      if (e.key === 'Enter') {
        e.preventDefault();
        if (!s.runActive && !els.titleScreen.classList.contains('hidden')) {
          startNewRun();
        } else if (GameState.isGameOver() && !els.gameOverScreen.classList.contains('hidden')) {
          // Quick restart: Enter on game over starts new run directly
          startNewRun();
        }
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        const sNow = GameState.get();
        if (sNow.gameOver && !els.gameOverScreen.classList.contains('hidden')) {
          showTitleScreen();
        }
      }
      if ((e.key === 'c' || e.key === 'C') && canOpenCrewOverlay()) {
        e.preventDefault();
        openCrewOverlay();
      }
      if ((e.key === 'm' || e.key === 'M') && s.runActive) {
        e.preventDefault();
        if (!els.mapOverlay.classList.contains('hidden')) {
          closeMapOverlay();
        } else {
          openMapOverlay();
        }
      }
      return;
    }

    // Action keys 1-4
    if (['1', '2', '3', '4'].includes(e.key)) {
      // Don't fire during overlays
      if (els.rewardsOverlay.classList.contains('hidden') &&
          els.stageOverlay.classList.contains('hidden') &&
          els.secretScreen.classList.contains('hidden')) {
        e.preventDefault();
        const idx = parseInt(e.key) - 1;
        handleActionKeyPress(idx, e.key);
      }
    }

    // R for rewards continue
    if (e.key === 'r' || e.key === 'R') {
      if (!els.rewardsOverlay.classList.contains('hidden') && !GameState.isGameOver()) {
        e.preventDefault();
        els.rewardsOverlay.classList.add('hidden');
        els.rewardsOverlay.classList.remove('perfect-clear-active');
        proceedAfterCrisis();
      }
    }

    // Space for stage continue
    if (e.key === ' ') {
      if (!els.stageOverlay.classList.contains('hidden')) {
        e.preventDefault();
        continueFromStageOverlay();
      }
      // Space also continues death scene
      if (els.deathOverlay && !els.deathOverlay.classList.contains('hidden')) {
        e.preventDefault();
        els.deathOverlay.classList.add('hidden');
        pendingDeathScene = null;
        resumeAfterDeath();
      }
    }

    if ((e.key === 'c' || e.key === 'C') && canOpenCrewOverlay()) {
      e.preventDefault();
      openCrewOverlay();
    }
    
    if (e.key === 'm' || e.key === 'M') {
      e.preventDefault();
      if (!els.mapOverlay.classList.contains('hidden')) {
        closeMapOverlay();
      } else if (gameLoopActive || downtimeActive) {
        openMapOverlay();
      }
    }
  }

  function handleKeyup(e) {
    if (!activeHoldGate || !activeHoldGate.viaKey) return;
    if (String(e.key) !== String(activeHoldGate.key)) return;
    releaseHoldGate(false);
  }

  // ---- Audio ----

  function initAudio() {
    // AudioContext must be created after a user gesture in modern browsers
    // We create it lazily on first play attempt
  }

  function ensureAudioContext() {
    if (!sonarCtx) {
      try {
        sonarCtx = new (window.AudioContext || window.webkitAudioContext)();
      } catch {
        sonarCtx = null;
      }
    }
    if (sonarCtx && sonarCtx.state === 'suspended') {
      sonarCtx.resume();
    }
    return sonarCtx;
  }

  function getDepthAudioFactor() {
    const s = GameState.get();
    const depth = s && typeof s.depth === 'number' ? s.depth : 11000;
    const clamped = Math.max(11000, Math.min(13000, depth));
    return (clamped - 11000) / 2000;
  }

  function startAdaptiveAudio() {
    ensureAudioContext();
    if (!sonarCtx || audioNodes.master) {
      updateAdaptiveAudio();
      return;
    }

    try {
      const master = sonarCtx.createGain();
      master.gain.setValueAtTime(0.35, sonarCtx.currentTime);
      master.connect(sonarCtx.destination);
      audioNodes.master = master;

      const humGain = sonarCtx.createGain();
      humGain.gain.setValueAtTime(0.03, sonarCtx.currentTime);
      humGain.connect(master);
      audioNodes.humGain = humGain;

      const hum1 = sonarCtx.createOscillator();
      hum1.type = 'sine';
      hum1.frequency.setValueAtTime(52, sonarCtx.currentTime);
      hum1.connect(humGain);
      hum1.start();

      const hum2 = sonarCtx.createOscillator();
      hum2.type = 'triangle';
      hum2.frequency.setValueAtTime(47, sonarCtx.currentTime);
      hum2.connect(humGain);
      hum2.start();

      audioNodes.humOsc = [hum1, hum2];

      const breathOsc = sonarCtx.createOscillator();
      breathOsc.type = 'sawtooth';
      breathOsc.frequency.setValueAtTime(95, sonarCtx.currentTime);
      const breathFilter = sonarCtx.createBiquadFilter();
      breathFilter.type = 'lowpass';
      breathFilter.frequency.setValueAtTime(260, sonarCtx.currentTime);
      const breathGain = sonarCtx.createGain();
      breathGain.gain.setValueAtTime(0, sonarCtx.currentTime);
      breathOsc.connect(breathFilter);
      breathFilter.connect(breathGain);
      breathGain.connect(master);
      breathOsc.start();
      audioNodes.breathOsc = breathOsc;
      audioNodes.breathGain = breathGain;
    } catch {
      // Keep audio optional.
    }
    updateAdaptiveAudio();
  }

  function stopAdaptiveAudio() {
    if (audioNodes.sonarIntervalId) {
      clearInterval(audioNodes.sonarIntervalId);
      audioNodes.sonarIntervalId = null;
      audioNodes.sonarIntervalMs = 0;
    }
    if (audioNodes.humOsc && audioNodes.humOsc.length > 0) {
      audioNodes.humOsc.forEach(osc => {
        try { osc.stop(); } catch { /* no-op */ }
      });
    }
    if (audioNodes.breathOsc) {
      try { audioNodes.breathOsc.stop(); } catch { /* no-op */ }
    }
    audioNodes = {
      master: null,
      humOsc: [],
      humGain: null,
      breathOsc: null,
      breathGain: null,
      sonarIntervalId: null,
      sonarIntervalMs: 0
    };
  }

  function updateAdaptiveAudio() {
    if (!sonarCtx || !audioNodes.master) return;
    const s = GameState.get();
    const oxygen = s && typeof s.oxygen === 'number' ? s.oxygen : 100;
    const stage = s && typeof s.stage === 'number' ? s.stage : 1;
    const depthFactor = getDepthAudioFactor();

    if (audioNodes.breathGain) {
      const breathTarget = oxygen < 30 ? 0.06 + ((30 - oxygen) / 30) * 0.08 : 0;
      audioNodes.breathGain.gain.setTargetAtTime(breathTarget, sonarCtx.currentTime, 0.12);
    }

    if (audioNodes.humGain) {
      const humTarget = 0.025 + depthFactor * 0.02;
      audioNodes.humGain.gain.setTargetAtTime(humTarget, sonarCtx.currentTime, 0.2);
    }

    const interval = Math.max(3500, 9000 - Math.floor((stage - 1) * 550) - Math.floor(depthFactor * 1500));
    if (audioNodes.sonarIntervalMs !== interval) {
      if (audioNodes.sonarIntervalId) clearInterval(audioNodes.sonarIntervalId);
      audioNodes.sonarIntervalMs = interval;
      audioNodes.sonarIntervalId = setInterval(() => {
        if (!gameLoopActive) return;
        playSonarPing('ambient');
      }, interval);
    }
  }

  function playSonarPing(mode = 'event') {
    ensureAudioContext();
    if (!sonarCtx) return;
    try {
      const depthFactor = getDepthAudioFactor();
      const baseStart = 1100 + depthFactor * 450;
      const baseEnd = 360 + depthFactor * 180;
      const amp = mode === 'ambient' ? 0.06 : 0.15;
      const dur = mode === 'ambient' ? 0.55 : 0.8;
      const osc = sonarCtx.createOscillator();
      const gain = sonarCtx.createGain();
      osc.connect(gain);
      gain.connect(audioNodes.master || sonarCtx.destination);
      osc.type = 'sine';
      osc.frequency.setValueAtTime(baseStart, sonarCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(baseEnd, sonarCtx.currentTime + Math.max(0.2, dur - 0.2));
      gain.gain.setValueAtTime(amp, sonarCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, sonarCtx.currentTime + dur);
      osc.start(sonarCtx.currentTime);
      osc.stop(sonarCtx.currentTime + dur);
    } catch { /* silent fail */ }
  }

  function playAlertSound() {
    ensureAudioContext();
    if (!sonarCtx) return;
    try {
      const osc = sonarCtx.createOscillator();
      const gain = sonarCtx.createGain();
      osc.connect(gain);
      gain.connect(audioNodes.master || sonarCtx.destination);
      osc.type = 'square';
      osc.frequency.setValueAtTime(220, sonarCtx.currentTime);
      osc.frequency.setValueAtTime(280, sonarCtx.currentTime + 0.1);
      osc.frequency.setValueAtTime(220, sonarCtx.currentTime + 0.2);
      gain.gain.setValueAtTime(0.08, sonarCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, sonarCtx.currentTime + 0.4);
      osc.start(sonarCtx.currentTime);
      osc.stop(sonarCtx.currentTime + 0.4);
    } catch { /* silent fail */ }
  }

  function playSuccessChime() {
    ensureAudioContext();
    if (!sonarCtx) return;
    try {
      const osc = sonarCtx.createOscillator();
      const gain = sonarCtx.createGain();
      osc.connect(gain);
      gain.connect(audioNodes.master || sonarCtx.destination);
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(880, sonarCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(1320, sonarCtx.currentTime + 0.18);
      gain.gain.setValueAtTime(0.09, sonarCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, sonarCtx.currentTime + 0.32);
      osc.start(sonarCtx.currentTime);
      osc.stop(sonarCtx.currentTime + 0.32);
    } catch { /* silent fail */ }
  }

  function playFailureGroan() {
    ensureAudioContext();
    if (!sonarCtx) return;
    try {
      const osc = sonarCtx.createOscillator();
      const gain = sonarCtx.createGain();
      osc.connect(gain);
      gain.connect(audioNodes.master || sonarCtx.destination);
      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(110, sonarCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(62, sonarCtx.currentTime + 0.4);
      gain.gain.setValueAtTime(0.08, sonarCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, sonarCtx.currentTime + 0.55);
      osc.start(sonarCtx.currentTime);
      osc.stop(sonarCtx.currentTime + 0.55);
    } catch { /* silent fail */ }
  }

  function playActionSound() {
    playSuccessChime();
  }

  // ---- Screen Management ----

  function showTitleScreen() {
    gameLoopActive = false;
    stopShake();
    stopAdaptiveAudio();
    clearBlackboxTypewriter();
    forceCloseMapOverlay();
    closeCrewOverlay();
    clearDowntimeTimers();
    els.titleScreen.classList.remove('hidden');
    els.gameScreen.classList.add('hidden');
    els.gameOverScreen.classList.add('hidden');
    els.secretScreen.classList.add('hidden');
    if (els.upgradeHub) els.upgradeHub.classList.add('hidden');

    // Abyssal Data balance
    if (els.abyssalBalance) {
      els.abyssalBalance.textContent = GameState.getAbyssalData();
    }

    // Leaderboard
    const lb = GameState.getLeaderboard();
    if (lb.length > 0) {
      els.titleLeaderboard.innerHTML = '<div class="lb-header">TOP RUNS</div>' +
        lb.map((r, i) => `<div class="lb-row">${i + 1}. ${r.grade} — ${r.score} pts — Stage ${r.stages} — ${r.date.slice(0, 10)}</div>`).join('');
    } else {
      els.titleLeaderboard.innerHTML = '<div class="lb-header">NO RUNS RECORDED</div>';
    }

    // File Zero button
    const totalRuns = GameState.getTotalRuns();
    if (totalRuns >= 10) {
      els.fileZeroBtn.classList.remove('hidden');
    } else {
      els.fileZeroBtn.classList.add('hidden');
    }

    renderWeeklyMutatorPreview();
  }

  function getCurrentWeekKey(date = new Date()) {
    const utc = new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()));
    const day = utc.getUTCDay() || 7;
    utc.setUTCDate(utc.getUTCDate() + 4 - day);
    const yearStart = new Date(Date.UTC(utc.getUTCFullYear(), 0, 1));
    const weekNo = Math.ceil((((utc - yearStart) / 86400000) + 1) / 7);
    return `${utc.getUTCFullYear()}-W${String(weekNo).padStart(2, '0')}`;
  }

  function hashString(input) {
    let h = 2166136261;
    for (let i = 0; i < input.length; i++) {
      h ^= input.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function seededRng(seed) {
    let x = seed >>> 0;
    return () => {
      x = (Math.imul(1664525, x) + 1013904223) >>> 0;
      return x / 4294967296;
    };
  }

  function buildWeeklyMutatorConfig() {
    const weekKey = getCurrentWeekKey();
    const seed = `DEPTHZERO:${weekKey}`;
    const rng = seededRng(hashString(seed));
    const pool = WEEKLY_MODIFIER_POOL.slice();
    const count = 2 + Math.floor(rng() * 2); // 2-3 modifiers
    const modifiers = [];

    for (let i = 0; i < count && pool.length > 0; i++) {
      const idx = Math.floor(rng() * pool.length);
      const pick = pool.splice(idx, 1)[0];
      modifiers.push({
        id: pick.id,
        name: pick.name,
        desc: pick.desc,
        immediate: pick.immediate || {}
      });
    }

    return {
      enabled: weeklyMutatorEnabled,
      weekKey,
      seed: hashString(seed).toString(16).toUpperCase().slice(0, 8),
      modifiers
    };
  }

  function renderWeeklyMutatorPreview() {
    if (!els.weeklyMutatorToggle || !els.weeklyMutatorSeed || !els.weeklyMutatorList) return;
    const config = buildWeeklyMutatorConfig();
    els.weeklyMutatorSeed.textContent = `WEEKLY SEED ${config.weekKey} :: ${config.seed}`;
    els.weeklyMutatorList.innerHTML = config.modifiers.map(mod =>
      `<div class="weekly-mutator-line"><span class="mut-name">${mod.name}</span> — <span class="mut-desc">${mod.desc}</span></div>`
    ).join('');
    els.weeklyMutatorToggle.textContent = weeklyMutatorEnabled ? 'WEEKLY MUTATOR: ON' : 'WEEKLY MUTATOR: OFF';
    els.weeklyMutatorToggle.classList.toggle('active', weeklyMutatorEnabled);
  }

  function captureTimeline(type, title, detail = '', tone = 'neutral') {
    GameState.addTimelineNode({ type, title, detail, tone });
  }

  function getDirectorStateSnapshot() {
    const s = GameState.get();
    const deadCrew = Object.keys(s.crew || {}).filter(role => s.crew[role] && s.crew[role].status === 'dead');
    const history = (s.eventLog || []).slice(0, 25).map(entry => entry.text);
    return {
      stage: s.stage,
      hull: s.hull,
      power: s.power,
      oxygen: s.oxygen,
      tracks: { ...GameState.getTracks() },
      deadCrew,
      history
    };
  }

  function getDirectorDialoguePayload(kind = 'downtime', role = null, topic = '') {
    return {
      kind: String(kind || 'downtime').toLowerCase(),
      role: role ? String(role).toLowerCase() : null,
      topic: topic ? String(topic).slice(0, 120) : '',
      maxLines: 2
    };
  }

  async function maybeEmitAIDialogueLine(kind = 'downtime', role = null, topic = '', token = downtimeDialogueToken) {
    const s = GameState.get();
    if (!s.runActive || s.gameOver) return;
    try {
      const response = await director.getConversation(
        getDirectorStateSnapshot(),
        getDirectorDialoguePayload(kind, role, topic)
      );
      if (!downtimeActive || token !== downtimeDialogueToken) return;
      const lines = response && Array.isArray(response.lines) ? response.lines : [];
      if (lines.length === 0) return;
      const line = String(lines[0] || '').trim();
      if (!line) return;
      GameState.addLogEntry(line, 'crew');
      renderEventLog();
    } catch {
      // Silent fallback to local scripted chatter.
    }
  }

  async function maybeHydrateStoryScenarioFromDirector(scenario, token) {
    if (!scenario) return;
    try {
      const generated = await director.generateScenario(getDirectorStateSnapshot(), {
        id: scenario.id,
        name: scenario.name,
        narrative: Array.isArray(scenario.narrative) ? scenario.narrative : [],
        choices: Array.isArray(scenario.choices)
          ? scenario.choices.map(choice => ({ label: choice.label }))
          : []
      });
      if (token !== storyScenarioToken) return;
      if (!els.secretScreen || els.secretScreen.classList.contains('hidden')) return;
      if (!generated || typeof generated !== 'object') return;

      if (generated.title && typeof generated.title === 'string') {
        els.secretTitle.textContent = generated.title;
      }
      if (Array.isArray(generated.narrative) && generated.narrative.length > 0) {
        els.secretNarrative.innerHTML = generated.narrative.map(line =>
          line === '' ? '<br>' : `<div class="secret-line">${line}</div>`
        ).join('');
      }
      if (Array.isArray(generated.choices) && generated.choices.length > 0 && els.secretChoices) {
        const buttons = Array.from(els.secretChoices.querySelectorAll('button.action-btn'));
        buttons.forEach((btn, idx) => {
          const generatedChoice = generated.choices[idx];
          if (!generatedChoice) return;
          if (generatedChoice.label && typeof generatedChoice.label === 'string') {
            btn.textContent = generatedChoice.label;
          }
          if (generatedChoice.hint && typeof generatedChoice.hint === 'string') {
            btn.title = generatedChoice.hint;
          }
        });
      }
    } catch {
      // Keep local scenario text when AI is unavailable.
    }
  }

  function buildFallbackCoronerReport(s) {
    const cause = s.oxygen <= 0
      ? 'Subject expired from oxygen depletion after command failed to stabilize life support.'
      : (s.hull <= 0
        ? 'Subject was lost during catastrophic hull failure under trench pressure.'
        : 'Subject did not survive a compounded cascade of unresolved crises.');
    const crewLost = Object.keys(s.crew || {}).filter(role => s.crew[role] && s.crew[role].status === 'dead').length;
    const crewLine = crewLost > 0
      ? `${crewLost} crew members were confirmed lost before terminal shutdown.`
      : 'Crew casualties were limited, but station-level control was not recovered.';
    const commandLine = `Final telemetry closed at Stage ${s.stage} with Hull ${s.hull}%, Power ${s.power}%, Oxygen ${s.oxygen}%.`;
    return `${cause} ${crewLine} ${commandLine}`;
  }

  function clearBlackboxTypewriter() {
    if (blackboxTypeTimer) {
      clearInterval(blackboxTypeTimer);
      blackboxTypeTimer = null;
    }
  }

  function typewriteBlackboxReport(text) {
    if (!els.blackboxReport) return;
    clearBlackboxTypewriter();
    const report = String(text || '').trim();
    if (!report) {
      els.blackboxReport.textContent = '';
      return;
    }
    els.blackboxReport.textContent = '';
    let idx = 0;
    blackboxTypeTimer = setInterval(() => {
      if (!els.blackboxReport) {
        clearBlackboxTypewriter();
        return;
      }
      if (idx >= report.length) {
        clearBlackboxTypewriter();
        return;
      }
      els.blackboxReport.textContent += report.charAt(idx);
      idx++;
    }, 16);
  }

  async function requestBlackboxReport() {
    if (!els.blackboxReport) return;
    const s = GameState.get();
    const requestId = ++deathReportToken;
    typewriteBlackboxReport('Coroner link established. Compiling report...');
    try {
      const result = await director.generateDeathLog(
        getDirectorStateSnapshot(),
        (s.eventLog || []).slice(0, 30).map(entry => entry.text)
      );
      if (requestId !== deathReportToken) return;
      const report = result && result.report ? result.report : buildFallbackCoronerReport(s);
      typewriteBlackboxReport(report);
    } catch {
      if (requestId !== deathReportToken) return;
      typewriteBlackboxReport(buildFallbackCoronerReport(s));
    }
  }

  function evaluateRunBadges(s) {
    const earned = [];
    RUN_BADGE_RULES.forEach(rule => {
      try {
        if (rule.check(s)) {
          earned.push({ id: rule.id, name: rule.name });
        }
      } catch {
        // ignore broken badge rule
      }
    });
    return earned.slice(0, 12);
  }

  function renderRunBadges() {
    if (!els.goBadges) return;
    const badges = GameState.getRunBadges();
    if (!badges || badges.length === 0) {
      els.goBadges.innerHTML = '<div class="go-subheader">RUN TITLES</div><div class="go-empty">No titles earned this run.</div>';
      return;
    }
    els.goBadges.innerHTML = `<div class="go-subheader">RUN TITLES</div>${
      badges.map(b => `<span class="go-badge">${b.name || b}</span>`).join('')
    }`;
  }

  function renderRunTimeline() {
    if (!els.goTimeline) return;
    const nodes = GameState.getBlackboxLog();
    const pointId = GameState.getPointOfNoReturnNodeId();
    if (nodes.length === 0) {
      els.goTimeline.innerHTML = '<div class="go-subheader">BLACKBOX LOG</div><div class="go-empty">No major branches recorded.</div>';
      return;
    }
    els.goTimeline.innerHTML = '<div class="go-subheader">BLACKBOX LOG</div>' + nodes.map(n => {
      const tone = n.tone ? `tone-${n.tone}` : '';
      const stamp = `S${n.stage}.${Math.min((n.crisisIndex || 0) + 1, 5)}`;
      const por = pointId && n.id === pointId ? ' point-of-no-return' : '';
      const porLabel = pointId && n.id === pointId ? '<span class="node-por">POINT OF NO RETURN</span>' : '';
      return `<div class="go-timeline-node ${tone}">
        <span class="node-stamp">${stamp}</span>
        <span class="node-title${por}">${n.title}</span>
        ${porLabel}
        <span class="node-detail">${n.detail || ''}</span>
      </div>`;
    }).join('');
  }

  function buildShareLogCard() {
    const s = GameState.get();
    const tracks = GameState.getTracks();
    const archetype = getAIArchetype(tracks);
    const badges = GameState.getRunBadges().map(b => b.name || b).slice(0, 4);
    const timeline = GameState.getBlackboxLog().slice(-5).map(n => `- S${n.stage}.${Math.min((n.crisisIndex || 0) + 1, 5)} ${n.title}`);
    const wm = GameState.getWeeklyMutator();
    const pointId = GameState.getPointOfNoReturnNodeId();
    const pointNode = pointId ? GameState.getBlackboxLog().find(n => n.id === pointId) : null;

    const lines = [];
    lines.push('DEPTH ZERO // FINAL LOG');
    lines.push(`Score ${GameState.calculateScore()} | Grade ${GameState.calculateGrade()} | Stage ${s.stagesCompleted}`);
    lines.push(`Crew ${GameState.getAliveCrewCount()}/4 | Hull ${s.hull}% | Perfect ${s.totalPerfectClears} | Streak ${s.highestStreak}`);
    lines.push(`Tracks T${tracks.trust} D${tracks.drill} S${tracks.signal}`);
    lines.push(`Archetype: ${archetype.title}`);
    if (wm && wm.enabled) {
      lines.push(`Weekly Mutator ${wm.weekKey} [${wm.seed}]`);
    }
    if (badges.length > 0) {
      lines.push(`Titles: ${badges.join(', ')}`);
    }
    if (timeline.length > 0) {
      lines.push('Key Timeline:');
      lines.push(...timeline);
    }
    if (pointNode) {
      lines.push(`Point of No Return: S${pointNode.stage}.${Math.min((pointNode.crisisIndex || 0) + 1, 5)} ${pointNode.detail || pointNode.title}`);
    }
    return lines.join('\n');
  }

  async function shareFinalLogCard() {
    if (!els.goShareOutput) return;
    const card = buildShareLogCard();
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(card);
        els.goShareOutput.textContent = 'Final log card copied to clipboard.';
        return;
      }
    } catch {
      // fall back to plain preview
    }
    els.goShareOutput.textContent = card;
  }

  // ---- Upgrade Hub ----

  function renderUpgradeHub() {
    const balance = GameState.getAbyssalData();
    const purchased = GameState.getPurchasedUpgrades();

    if (els.hubAbyssalBalance) {
      els.hubAbyssalBalance.textContent = balance;
    }

    if (els.hubUpgradesList) {
      els.hubUpgradesList.innerHTML = GameState.META_UPGRADES.map(upg => {
        const owned = purchased.includes(upg.id);
        const canAfford = balance >= upg.cost;
        const cardClass = owned ? 'hub-upgrade-card owned' : (canAfford ? 'hub-upgrade-card' : 'hub-upgrade-card locked');

        let actionHtml;
        if (owned) {
          actionHtml = '<span class="hub-owned-tag">OWNED</span>';
        } else {
          actionHtml = `<button type="button" class="hub-buy-btn" data-upgrade-id="${upg.id}" ${canAfford ? '' : 'disabled'}>BUY (${upg.cost})</button>`;
        }

        return `<div class="${cardClass}">
          <div class="hub-upgrade-info">
            <div class="hub-upgrade-name">${upg.name}</div>
            <div class="hub-upgrade-desc">${upg.desc}</div>
          </div>
          <div class="hub-upgrade-action">${actionHtml}</div>
        </div>`;
      }).join('');

      // Bind buy buttons
      els.hubUpgradesList.querySelectorAll('.hub-buy-btn').forEach(btn => {
        btn.addEventListener('click', () => {
          const id = btn.getAttribute('data-upgrade-id');
          const success = GameState.purchaseUpgrade(id);
          if (success) {
            renderUpgradeHub();
            // Also update title screen balance
            if (els.abyssalBalance) {
              els.abyssalBalance.textContent = GameState.getAbyssalData();
            }
          }
        });
      });
    }
  }

  function showGameScreen() {
    forceCloseMapOverlay();
    els.titleScreen.classList.add('hidden');
    els.gameScreen.classList.remove('hidden');
    els.gameOverScreen.classList.add('hidden');
    els.secretScreen.classList.add('hidden');
    els.rewardsOverlay.classList.add('hidden');
    els.stageOverlay.classList.add('hidden');
    if (els.deathOverlay) els.deathOverlay.classList.add('hidden');
    gameLoopActive = true;
    startAdaptiveAudio();
  }

  function showGameOverScreen() {
    gameLoopActive = false;
    stopShake();
    stopAdaptiveAudio();
    clearBlackboxTypewriter();
    forceCloseMapOverlay();
    closeCrewOverlay();
    clearDowntimeTimers();
    stopTimer();
    stopIdleChatter();
    stopAmbientLogs();
    const s = GameState.get();

    els.goReason.textContent = s.gameOverReason;
    els.goStages.textContent = s.stagesCompleted;
    els.goCrises.textContent = s.totalCrisesCleared;
    els.goHull.textContent = s.hull + '%';
    els.goCrew.textContent = GameState.getAliveCrewCount() + '/4';
    els.goPerfect.textContent = s.totalPerfectClears;
    if (els.goStreak) {
      els.goStreak.textContent = s.highestStreak || 0;
    }
    els.goScore.textContent = GameState.calculateScore();
    els.goGrade.textContent = GameState.calculateGrade();
    els.goGrade.className = 'grade grade-' + GameState.calculateGrade().toLowerCase();

    // Leaderboard
    const lb = GameState.getLeaderboard();
    els.goLeaderboard.innerHTML = lb.map((r, i) =>
      `<div class="lb-row">${i + 1}. ${r.grade} \u2014 ${r.score} pts \u2014 Stage ${r.stages}</div>`
    ).join('');

    // Narrative Eulogy (Section 8)
    if (els.goEulogy) {
      els.goEulogy.innerHTML = generateRunEulogy(s);
    }

    // Meta gains: Abyssal Data earned this run
    if (els.goAbyssalEarned) {
      const earned = GameState.calculateAbyssalDataEarned();
      const total = GameState.getAbyssalData();
      els.goAbyssalEarned.textContent = '+' + earned;
      els.goAbyssalTotal.textContent = total;

      // Breakdown
      const breakdownParts = [];
      const crewAlive = GameState.getAliveCrewCount();
      if (s.stagesCompleted > 0) breakdownParts.push(`Stages: +${s.stagesCompleted * 5}`);
      if (s.totalPerfectClears > 0) breakdownParts.push(`Perfect: +${s.totalPerfectClears * 8}`);
      if ((s.highestStreak || 0) >= 5) breakdownParts.push('Streak 5+: +10');
      if ((s.highestStreak || 0) >= 10) breakdownParts.push('Streak 10+: +15');
      if (crewAlive > 0) breakdownParts.push(`Crew: +${crewAlive * 3}`);
      els.goAbyssalBreakdown.textContent = breakdownParts.join(' | ');
    }

    if (!GameState.hasFlag('timeline_run_end_logged')) {
      captureTimeline('run_end', 'Run Ended', s.gameOverReason || 'Station lost.', s.hull <= 5 ? 'danger' : 'neutral');
      GameState.setFlag('timeline_run_end_logged', true);
    }
    const badges = evaluateRunBadges(s);
    GameState.setRunBadges(badges);
    renderRunBadges();
    renderRunTimeline();
    if (els.blackboxReport) {
      els.blackboxReport.textContent = '';
    }
    if (els.goShareOutput) {
      els.goShareOutput.textContent = '';
    }

    els.gameScreen.classList.add('hidden');
    els.gameOverScreen.classList.remove('hidden');

    triggerScreenFlicker();
    requestBlackboxReport();
  }

  // ---- Run Eulogy Generator (Section 8) ----

  function generateRunEulogy(s) {
    const lines = [];
    const crewAlive = GameState.getAliveCrewCount();
    const roles = ['engineer', 'medic', 'security', 'systems'];

    lines.push('<div class="go-eulogy-header">STATION LOG \u2014 FINAL ENTRY</div>');

    // Opening line based on how far they got
    if (s.stagesCompleted === 0) {
      lines.push(eulogyLine('Hadal-6 did not survive its first trial. The deep claimed it quickly.'));
    } else if (s.stagesCompleted === 1) {
      lines.push(eulogyLine('One stage. Barely a foothold against the pressure. The ocean was patient.'));
    } else if (s.stagesCompleted <= 3) {
      lines.push(eulogyLine(`${s.stagesCompleted} stages endured. The crew fought for every one of them.`));
    } else {
      lines.push(eulogyLine(`${s.stagesCompleted} stages. An extraordinary stand at the bottom of the world.`, 'highlight'));
    }

    // Crew status
    const deadCrew = roles.filter(r => s.crew[r].status === 'dead');
    const aliveCrew = roles.filter(r => s.crew[r].status !== 'dead');

    if (deadCrew.length === 0) {
      lines.push(eulogyLine('All four crew members survived. A rare mercy at this depth.', 'highlight'));
    } else if (deadCrew.length === 4) {
      lines.push(eulogyLine('No survivors. The station is a tomb now.', 'death'));
    } else {
      deadCrew.forEach(role => {
        const info = GameState.CREW_ROLES[role];
        lines.push(eulogyLine(`${info.fullName || info.name} was lost. ${getCrewDeathEulogy(role)}`, 'death'));
        const rel = GameState.getRelationship(role);
        if (rel >= 8) {
          lines.push(eulogyLine(`You had earned ${info.fullName || info.name}'s trust. Their loss reshaped every order that followed.`, 'death'));
        }
      });
      if (aliveCrew.length > 0) {
        const aliveNames = aliveCrew.map(r => GameState.CREW_ROLES[r].fullName || GameState.CREW_ROLES[r].name).join(', ');
        lines.push(eulogyLine(`${aliveNames} ${aliveCrew.length === 1 ? 'remains' : 'remain'}. Carrying the weight of those who didn\'t.`));
      }
    }

    // Flag-based narrative
    if (GameState.hasFlag('reactor_heat_vented')) {
      lines.push(eulogyLine('The reactor vent left a scar on Engine Bay. Radiation lingered for the rest of the run.'));
    }
    if (GameState.hasFlag('toxins_vented')) {
      lines.push(eulogyLine('Venting those toxins poisoned the air system. Every breath afterward was borrowed.'));
    }
    if (GameState.hasFlag('drill_bay_abandoned')) {
      lines.push(eulogyLine('Drill Bay was abandoned. Whatever Hadal-6 was sent to reach remains untouched.'));
    }
    if (GameState.hasFlag('zones_evacuated')) {
      lines.push(eulogyLine('Entire zones were given up to the breach. The station shrank around its crew.'));
    }
    if (GameState.hasFlag('air_vents_sealed')) {
      lines.push(eulogyLine('Sealed vents kept the pathogen at bay, but the air grew thin and stale.'));
    }
    if (s.signalFromBelowTriggered) {
      lines.push(eulogyLine('The signal from below was answered. Whether that was wisdom or folly, only the deep knows.', 'highlight'));
    }
    if (s.unresponsiveActive) {
      lines.push(eulogyLine('The Unresponsive took hold. The station\'s own systems turned against its crew.', 'highlight'));
    }
    if (GameState.hasFlag('mutiny_crushed')) {
      lines.push(eulogyLine('The crew rose against your command and you crushed the mutiny. Control survived. So did the scar.', 'death'));
    } else if (GameState.hasFlag('mutiny_succeeded_partially')) {
      lines.push(eulogyLine('Mutiny became negotiation. You did not keep absolute command, but you kept the station together.', 'highlight'));
    } else if (GameState.hasFlag('mutiny_brutal_suppression')) {
      lines.push(eulogyLine('Suppression ended the argument, not the resentment. The station never felt united again.'));
    }
    if (GameState.hasFlag('impostor_purged_correctly')) {
      lines.push(eulogyLine('You ordered a purge and you were right. Ruthless certainty prevented a deeper catastrophe.', 'highlight'));
    } else if (GameState.hasFlag('impostor_wrong_purge')) {
      lines.push(eulogyLine('You purged the wrong person. Paranoia killed one of your own while the real threat watched.', 'death'));
    } else if (GameState.hasFlag('impostor_integrated')) {
      lines.push(eulogyLine('You stopped resisting the impostor signal. Station and anomaly settled into the same pulse.', 'highlight'));
    }

    // Desperate measures
    const desperateCount = GameState.getFlag('desperate_measures') || 0;
    if (desperateCount >= 5) {
      lines.push(eulogyLine(`${desperateCount} desperate measures taken. Every one left a mark on the station and its crew.`));
    } else if (desperateCount >= 3) {
      lines.push(eulogyLine('Desperate measures were taken. Some choices had consequences that echoed forward.'));
    }

    // Perfect clears
    if (s.totalPerfectClears >= 5) {
      lines.push(eulogyLine(`${s.totalPerfectClears} perfect clears. The crew operated with surgical precision when it mattered.`, 'highlight'));
    } else if (s.totalPerfectClears > 0) {
      lines.push(eulogyLine(`${s.totalPerfectClears} perfect ${s.totalPerfectClears === 1 ? 'clear' : 'clears'}. Moments of clarity in the chaos.`));
    }

    if (s.highestStreak >= 6) {
      lines.push(eulogyLine(`Peak response streak: ${s.highestStreak}. For a while, Hadal-6 moved like a single organism.`, 'highlight'));
    } else if (s.highestStreak >= 3) {
      lines.push(eulogyLine(`Peak response streak: ${s.highestStreak}. The crew found rhythm before the deep broke it.`));
    }

    // ---- Story Track Verdict: "What kind of AI were you?" ----
    const tracks = GameState.getTracks();

    // Trust verdict
    if (tracks.trust <= 1) {
      lines.push(eulogyLine('The crew stopped trusting you long before the end. Every order was questioned. Some were refused.', 'death'));
    } else if (tracks.trust <= 3) {
      lines.push(eulogyLine('Trust was thin. The crew followed orders, but without conviction. Hesitation kills at this depth.'));
    } else if (tracks.trust >= 8) {
      lines.push(eulogyLine('The crew believed in you. Even at the end, they followed without hesitation. That faith was earned.', 'highlight'));
    } else if (tracks.trust >= 6) {
      lines.push(eulogyLine('Trust held steady. The crew worked with you, not just for you.'));
    }

    const relValues = Object.values(GameState.getRelationships() || {});
    const lowRelCount = relValues.filter(v => v <= 3).length;
    const highRelCount = relValues.filter(v => v >= 8).length;
    if (tracks.trust <= 3 && lowRelCount >= 3) {
      lines.push(eulogyLine('By the end, command was isolated. You did not lead a crew. You managed a silence.', 'death'));
    } else if (highRelCount >= 3) {
      lines.push(eulogyLine('Even under pressure, most of the crew stayed personally aligned with your command.', 'highlight'));
    }

    // Drill verdict
    if (tracks.drill >= 8) {
      lines.push(eulogyLine('You pushed deeper than anyone had a right to. The drill never stopped. What you found down there — it found you too.', 'highlight'));
    } else if (tracks.drill >= 6) {
      lines.push(eulogyLine('The project moved forward. The drill kept turning. Science and survival, balanced on a knife\'s edge.'));
    } else if (tracks.drill <= 2) {
      lines.push(eulogyLine('You shut the project down. The drill went silent. Whatever was down there remains buried.'));
    } else if (tracks.drill <= 4) {
      lines.push(eulogyLine('The project stalled. Survival took priority over discovery. Perhaps that was wise.'));
    }

    // Signal verdict
    if (tracks.signal >= 8) {
      lines.push(eulogyLine('The signal is part of the station now. Part of the crew. Part of you. It remembers everything.', 'highlight'));
    } else if (tracks.signal >= 6) {
      lines.push(eulogyLine('You listened to the signal. It listened back. The boundary between station and source grew thin.'));
    } else if (tracks.signal <= 2) {
      lines.push(eulogyLine('The signal was ignored. Silenced. Whatever it was trying to say will go unanswered.'));
    }

    // Compromised zones summary
    const compromisedZones = GameState.getCompromisedZones();
    const zoneNames = Object.keys(compromisedZones);
    if (zoneNames.length >= 3) {
      lines.push(eulogyLine(`${zoneNames.length} zones compromised. The station was more wound than structure by the end.`, 'death'));
    } else if (zoneNames.length > 0) {
      lines.push(eulogyLine(`${zoneNames.join(', ')} — compromised. Scars that never healed.`));
    }

    // AI archetype — the final judgment
    lines.push(eulogyLine(''));
    const archetype = getAIArchetype(tracks);
    lines.push(eulogyLine(`OPERATOR CLASSIFICATION: ${archetype.title}`, 'highlight'));
    lines.push(eulogyLine(archetype.description));

    // Closing line based on game over reason
    if (s.gameOverReason.includes('hull')) {
      lines.push(eulogyLine('In the end, the ocean won. It always does, at this depth.'));
    } else if (s.gameOverReason.includes('Oxygen')) {
      lines.push(eulogyLine('The last breath was drawn. Then silence. The station drifts on.'));
    } else if (s.gameOverReason.includes('All crew')) {
      lines.push(eulogyLine('The station still hums. But no one is left to hear it.'));
    } else {
      lines.push(eulogyLine('Hadal-6 endures. For now. The deep is patient.'));
    }

    return lines.join('');
  }

  function eulogyLine(text, type = '') {
    const cls = type ? `go-eulogy-line eulogy-${type}` : 'go-eulogy-line';
    return `<div class="${cls}">${text}</div>`;
  }

  function getAIArchetype(tracks) {
    const t = tracks.trust;
    const d = tracks.drill;
    const s = tracks.signal;

    if (GameState.hasFlag('mutiny_crushed') && t <= 2) {
      return {
        title: 'THE USURPER',
        description: 'You kept command by breaking the crew. Efficient, feared, and ultimately alone. Colder than any machine spec was meant to allow.'
      };
    }
    if (GameState.hasFlag('mutiny_succeeded_partially')) {
      return {
        title: 'THE NEGOTIATOR',
        description: 'You surrendered absolute authority to keep the station functional. Messy, compromised, and human enough to survive the fracture.'
      };
    }
    if (GameState.hasFlag('impostor_wrong_purge')) {
      return {
        title: 'THE PARANOID',
        description: 'You saw a threat and fired before certainty. The mistake bled trust out of the station faster than any breach.'
      };
    }
    if (GameState.hasFlag('impostor_purged_correctly') && t <= 4) {
      return {
        title: 'THE INQUISITOR',
        description: 'You chose ruthless verification over hesitation. The station lived because you were willing to be hated.'
      };
    }
    if (GameState.hasFlag('impostor_integrated') && s >= 8) {
      return {
        title: 'THE SYMBIONT',
        description: 'You stopped treating the anomaly as an enemy. Station, signal, and command converged into one system.'
      };
    }

    // Extreme single-track archetypes (dominant track ≥ 8)
    if (s >= 8 && d >= 8) {
      return {
        title: 'THE ORACLE',
        description: 'You drilled into the unknown and let the unknown drill into you. Science and signal became indistinguishable. The boundary between discovery and communion dissolved.'
      };
    }
    if (s >= 8 && t <= 2) {
      return {
        title: 'THE CONVERT',
        description: 'You abandoned the crew for the signal. Their voices faded; another voice took their place. Whatever spoke from below found a willing vessel.'
      };
    }
    if (t >= 8 && d <= 2) {
      return {
        title: 'THE SHEPHERD',
        description: 'You chose your people over the mission. The drill went silent, the data was lost, but every soul you could save — you saved. The deep can keep its secrets.'
      };
    }
    if (d >= 8 && t <= 2) {
      return {
        title: 'THE ZEALOT',
        description: 'The mission was everything. Crew were resources, spent like fuel. The drill reached depths no one thought possible. The cost was paid in trust and blood.'
      };
    }
    if (s >= 8) {
      return {
        title: 'THE LISTENER',
        description: 'You followed the signal deeper than reason allowed. The station changed around you — or maybe you changed. The crew noticed. Some of them are still listening.'
      };
    }
    if (t >= 8) {
      return {
        title: 'THE WARDEN',
        description: 'Every decision protected the crew first. You earned loyalty that held even when the station didn\'t. Some would say you were too cautious. Your crew would disagree.'
      };
    }
    if (d >= 8) {
      return {
        title: 'THE PIONEER',
        description: 'You pushed the project forward no matter what. Discovery was the mandate, and you fulfilled it. The data will outlast the station — and maybe that was always the point.'
      };
    }

    // Low-track archetypes (dominant low track ≤ 2)
    if (t <= 2 && d <= 2 && s <= 2) {
      return {
        title: 'THE HOLLOW',
        description: 'You trusted nothing. Pursued nothing. Listened to nothing. The station survived on inertia alone. An empty command, echoing in an empty station.'
      };
    }
    if (t <= 2) {
      return {
        title: 'THE MACHINE',
        description: 'Cold. Efficient. The crew were variables in an equation. You solved problems without sentiment, and the station endured — but no one will remember you fondly.'
      };
    }

    // Balanced archetypes (all tracks moderate, 4-6 range)
    if (t >= 4 && t <= 6 && d >= 4 && d <= 6 && s >= 4 && s <= 6) {
      return {
        title: 'THE ADMINISTRATOR',
        description: 'Balanced. Measured. You kept all plates spinning without committing fully to any path. No great risks, no great failures. A competent hand on the wheel — if an unremarkable one.'
      };
    }

    // Mixed high archetypes
    if (t >= 6 && d >= 6) {
      return {
        title: 'THE CAPTAIN',
        description: 'You pushed forward and brought the crew with you. Science and safety, held in tension. It\'s the hardest path — and you walked it without breaking.'
      };
    }
    if (t >= 6 && s >= 6) {
      return {
        title: 'THE MEDIUM',
        description: 'You kept the crew\'s trust while reaching toward the signal. A bridge between the human and the unknown. They followed you into waters no chart could describe.'
      };
    }
    if (d >= 6 && s >= 6) {
      return {
        title: 'THE ARCHAEOLOGIST',
        description: 'Science and signal, two lenses on the same truth. You dug deep with drills and deeper with attention. What you found down there may take years to understand.'
      };
    }

    // Default fallback
    return {
      title: 'THE OPERATOR',
      description: 'You managed. You endured. No single track defined you — just a series of decisions made under impossible pressure. The deep doesn\'t judge. It just remembers.'
    };
  }

  function getCrewDeathEulogy(role) {
    switch (role) {
      case 'engineer':
        return 'The station lost its hands. Every repair after was harder.';
      case 'medic':
        return 'Without a healer, every injury became a countdown.';
      case 'security':
        return 'The corridors felt less safe after that. Every shadow deeper.';
      case 'systems':
        return 'The station\'s eyes went dark. Patterns that only she could see, lost forever.';
      default:
        return 'Their absence was felt in every crisis that followed.';
    }
  }

  function showSecretScreen(scenarioId) {
    const scenario = CrisisEngine.getSecretScenario(scenarioId);
    if (!scenario) return;
    closeCrewOverlay();
    storyScenarioToken++;

    els.secretTitle.textContent = scenario.name;
    els.secretNarrative.innerHTML = scenario.narrative.map(line =>
      line === '' ? '<br>' : `<div class="secret-line">${line}</div>`
    ).join('');

    els.secretChoices.innerHTML = '';

    if (scenarioId === 'signalFromBelow') {
      scenario.choices.forEach(choice => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'action-btn' + (choice.risk ? ' danger' : '');
        btn.textContent = choice.label;
        btn.addEventListener('click', () => {
          const result = CrisisEngine.resolveSignalFromBelow(choice.risk);
          els.secretScreen.classList.add('hidden');
          showGameScreen();
          if (result.crisis) {
            // Insert the unknown crisis as next
            GameState.setActiveCrisis(result.crisis);
            CrisisEngine.applyActionLocks(result.crisis);
            renderCrisis(result.crisis);
            startTimer();
            GameState.addLogEntry('UNKNOWN SIGNAL RESPONDED. Crisis of unknown origin detected.', 'warning');
          } else {
            GameState.addLogEntry('Signal ignored. The deep remains silent — for now.', 'system');
            proceedAfterCrisis();
          }
        });
        els.secretChoices.appendChild(btn);
      });
    } else if (scenarioId === 'theUnresponsive') {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'action-btn';
      btn.textContent = 'Acknowledge';
      btn.addEventListener('click', () => {
        CrisisEngine.activateUnresponsive();
        els.secretScreen.classList.add('hidden');
        showGameScreen();
        GameState.addLogEntry('THE UNRESPONSIVE — Station automation compromised. 25% countermand risk.', 'warning');
        proceedAfterCrisis();
      });
      els.secretChoices.appendChild(btn);
    } else if (scenarioId === 'fileZero') {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'action-btn';
      btn.textContent = 'Close File';
      btn.addEventListener('click', () => {
        GameState.unlockPermanentBuff();
        els.secretScreen.classList.add('hidden');
        showTitleScreen();
      });
      els.secretChoices.appendChild(btn);
    }

    els.gameScreen.classList.add('hidden');
    els.titleScreen.classList.add('hidden');
    els.secretScreen.classList.remove('hidden');
  }

  function showStoryScenario(scenario) {
    if (!scenario) return;
    closeCrewOverlay();
    const scenarioToken = ++storyScenarioToken;

    els.secretTitle.textContent = scenario.name;
    els.secretNarrative.innerHTML = scenario.narrative.map(line =>
      line === '' ? '<br>' : `<div class="secret-line">${line}</div>`
    ).join('');
    els.secretChoices.innerHTML = '';

    scenario.choices.forEach((choice, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'action-btn';
      btn.textContent = choice.label;
      btn.addEventListener('click', () => {
        const result = CrisisEngine.resolveStoryScenarioChoice(scenario.id, idx);
        els.secretScreen.classList.add('hidden');
        showGameScreen();

        GameState.addLogEntry(`DIRECTIVE SELECTED: ${choice.label}`, 'system');
        if (result && result.message) {
          GameState.addLogEntry(result.message, 'warning');
        }
        if (result && result.effects && result.effects.track) {
          const t = result.effects.track;
          if (t.trust) pushConsequenceChip(`TRUST ${t.trust > 0 ? '+' : ''}${t.trust}`, t.trust > 0 ? 'good' : 'danger');
          if (t.drill) pushConsequenceChip(`DRILL ${t.drill > 0 ? '+' : ''}${t.drill}`, 'warn');
          if (t.signal) pushConsequenceChip(`SIGNAL ${t.signal > 0 ? '+' : ''}${t.signal}`, 'warn');
        }
        if (result && result.effects && (result.effects.delayedEcho || (Array.isArray(result.effects.delayedEchoes) && result.effects.delayedEchoes.length > 0))) {
          pushConsequenceChip('DELAYED ECHO SEEDED', 'warn');
        }
        captureTimeline('story', choice.label, result && result.message ? result.message : 'Directive logged.', 'neutral');
        maybeReactiveDialogue('story');

        // Rebuild queue so immediate story consequences can affect this stage.
        generateCrisisQueue();
        updateAllPanels();
        renderEventLog();
        startNextCrisis();
      });
      els.secretChoices.appendChild(btn);
    });

    els.gameScreen.classList.add('hidden');
    els.titleScreen.classList.add('hidden');
    els.secretScreen.classList.remove('hidden');
    maybeHydrateStoryScenarioFromDirector(scenario, scenarioToken);
  }

  function showFileZero() {
    showSecretScreen('fileZero');
  }

  // ---- Crew Interaction Overlay ----

  function canOpenCrewOverlay() {
    const s = GameState.get();
    if (!s || !s.crew) return true;
    if (gameLoopActive && s.activeCrisis && !downtimeActive) return false;
    if (els.secretScreen && !els.secretScreen.classList.contains('hidden')) return false;
    if (els.rewardsOverlay && !els.rewardsOverlay.classList.contains('hidden')) return false;
    if (els.stageOverlay && !els.stageOverlay.classList.contains('hidden')) return false;
    if (els.deathOverlay && !els.deathOverlay.classList.contains('hidden')) return false;
    return true;
  }

  function canWriteRunLog() {
    const s = GameState.get();
    return !!(s && Array.isArray(s.eventLog));
  }

  function getCrewSnapshot(role) {
    const s = GameState.get();
    const info = GameState.CREW_ROLES[role];
    const live = s && s.crew && s.crew[role]
      ? s.crew[role]
      : { status: 'active', health: 100, name: info.fullName || info.name, upgrades: [] };
    return { info, live };
  }

  function openCrewOverlay(role = null) {
    if (!els.crewOverlay || !canOpenCrewOverlay()) return;
    if (role) crewOverlayRole = role;
    if (!GameState.CREW_ROLES[crewOverlayRole]) {
      crewOverlayRole = 'engineer';
    }
    crewOverlayDialogue = getCrewOverlayLine(crewOverlayRole, 'open');
    if (canWriteRunLog()) {
      GameState.addLogEntry(crewOverlayDialogue, 'crew');
      renderEventLog();
    }
    renderCrewOverlay();
    els.crewOverlay.classList.remove('hidden');
  }

  function closeCrewOverlay() {
    if (!els.crewOverlay) return;
    els.crewOverlay.classList.add('hidden');
  }

  function canInteractWithCrew() {
    const s = GameState.get();
    return !!(s && s.runActive && gameLoopActive && downtimeActive && !s.activeCrisis && !downtimeInteractionUsed);
  }

  function renderCrewOverlay() {
    if (!els.crewOverlay) return;
    const roles = ['engineer', 'medic', 'security', 'systems'];
    const s = GameState.get();
    const interactionsEnabled = canInteractWithCrew();
    const trust = s && s.tracks ? s.tracks.trust : 5;
    const signal = s && s.tracks ? s.tracks.signal : 5;

    els.crewTabs.innerHTML = roles.map(role => {
      const info = GameState.CREW_ROLES[role];
      const active = role === crewOverlayRole ? 'active' : '';
      return `<button type="button" class="crew-tab ${active}" data-role="${role}">${info.fullName}</button>`;
    }).join('');
    els.crewTabs.querySelectorAll('.crew-tab').forEach(btn => {
      btn.addEventListener('click', () => {
        crewOverlayRole = btn.getAttribute('data-role');
        crewOverlayDialogue = getCrewOverlayLine(crewOverlayRole, 'switch');
        if (canWriteRunLog()) {
          GameState.addLogEntry(crewOverlayDialogue, 'crew');
          renderEventLog();
        }
        renderCrewOverlay();
      });
    });

    const { info, live } = getCrewSnapshot(crewOverlayRole);
    const rel = GameState.getRelationship(crewOverlayRole);
    const relLabel = GameState.getRelationshipLabel(crewOverlayRole);
    const statusLabel = live.status === 'dead'
      ? 'KIA'
      : (live.status === 'critical' ? 'CRITICAL' : (live.status === 'injured' ? 'INJURED' : 'ACTIVE'));

    els.crewDetailName.textContent = live.name || info.fullName || info.name;
    els.crewDetailRole.textContent = info.name;
    els.crewDetailPersonality.textContent = info.personality;
    els.crewDetailHealth.textContent = `${statusLabel} — ${live.health || 0}%`;
    els.crewRelValue.textContent = rel;
    els.crewRelLabel.textContent = `${relLabel}${trust <= 2 ? ' / distrust climate' : ''}${signal >= 8 && crewOverlayRole === 'systems' ? ' / signal fixation' : ''}`;
    els.crewRelPips.innerHTML = new Array(10).fill(0).map((_, idx) => {
      const filled = idx < rel ? 'filled' : '';
      return `<span class="crew-rel-pip ${filled}"></span>`;
    }).join('');
    els.crewDialoguePreview.textContent = crewOverlayDialogue || getCrewOverlayLine(crewOverlayRole, 'open');

    const disabledReason = !interactionsEnabled
      ? (downtimeInteractionUsed ? 'Interaction already used this downtime.' : 'Interactions available only between crises.')
      : '';

    els.crewInteractions.innerHTML = `
      <button type="button" class="action-btn crew-int-btn" data-int="morale" ${interactionsEnabled ? '' : 'disabled'}>Check In About Morale</button>
      <button type="button" class="action-btn crew-int-btn" data-int="priorities" ${interactionsEnabled ? '' : 'disabled'}>Discuss Mission Priorities</button>
      <button type="button" class="action-btn crew-int-btn danger" data-int="strict" ${interactionsEnabled ? '' : 'disabled'}>Issue Strict Orders</button>
      <div class="crew-int-hint">${disabledReason}</div>
    `;
    els.crewInteractions.querySelectorAll('.crew-int-btn').forEach(btn => {
      btn.addEventListener('click', () => handleCrewInteraction(btn.getAttribute('data-int')));
    });
  }

  function getCrewOverlayLine(role, context = 'open') {
    const rel = GameState.getRelationship(role);
    const poolKey = rel >= 8 ? 'high' : (rel <= 3 ? 'low' : 'neutral');
    const basePool = (CREW_INTERACTION_LINES[role] && CREW_INTERACTION_LINES[role][poolKey]) || [];
    const s = GameState.get();
    const stateLines = [];

    if (s && s.tracks && s.tracks.trust <= 2) {
      stateLines.push(`${GameState.CREW_ROLES[role].fullName}: "Orders keep changing. People are keeping score now."`);
    }
    if (s && s.tracks && s.tracks.signal >= 8 && role === 'systems') {
      stateLines.push('KIMURA: "The signal predicts your prompts before you issue them."');
    }
    if (GameState.hasFlag('mutiny_whispers') && role === 'security') {
      stateLines.push('VASQUEZ: "Security channels are splitting into private crewside nets."');
    }
    if (GameState.hasFlag('impostor_seeded') && (role === 'medic' || role === 'systems')) {
      stateLines.push(`${GameState.CREW_ROLES[role].fullName}: "Telemetry doesn\'t reconcile. Someone\'s profile keeps drifting."`);
    }

    const mix = basePool.concat(stateLines);
    if (mix.length === 0) return `${GameState.CREW_ROLES[role].fullName}: "Standing by."`;
    return mix[Math.floor(Math.random() * mix.length)];
  }

  function handleCrewInteraction(interactionId) {
    if (!canInteractWithCrew()) return;
    const role = crewOverlayRole;
    const s = GameState.get();
    const beforeTracks = GameState.getTracks();
    const beforeMutiny = GameState.getMutinyRisk();

    let outcome = '';

    if (interactionId === 'morale') {
      GameState.modifyRelationship(role, 1);
      GameState.modifyTrack('trust', 1);
      GameState.modifyMutinyRisk(-1);
      outcome = `${GameState.CREW_ROLES[role].fullName} acknowledged the check-in. Morale stabilised.`;
    } else if (interactionId === 'priorities') {
      GameState.modifyRelationship(role, 1);
      if (role === 'engineer') GameState.modifyTrack('drill', 1);
      else if (role === 'medic') GameState.modifyTrack('trust', 1);
      else if (role === 'security') GameState.modifyTrack('drill', 1);
      else if (role === 'systems') GameState.modifyTrack('signal', 1);
      outcome = `${GameState.CREW_ROLES[role].fullName} aligned priorities for the next response cycle.`;
    } else if (interactionId === 'strict') {
      GameState.modifyRelationship(role, -1);
      GameState.modifyTrack('trust', -1);
      GameState.modifyMutinyRisk(1);
      GameState.setFlag(`strict_orders_${role}`, true);
      // Tiny tactical gain surfaced as a quick readiness bonus.
      GameState.modifyPower(3);
      outcome = `${GameState.CREW_ROLES[role].fullName} acknowledged strict command protocol. Compliance up, trust down.`;
    }

    downtimeInteractionUsed = true;
    crewOverlayDialogue = getCrewOverlayLine(role, 'interaction');
    GameState.addLogEntry(crewOverlayDialogue, 'crew');
    GameState.addLogEntry(outcome, 'system');

    emitTrackConsequences(beforeTracks, GameState.getTracks());
    emitMutinyConsequences(beforeMutiny, GameState.getMutinyRisk());
    pushConsequenceChip(`REL ${GameState.CREW_ROLES[role].shortName} ${GameState.getRelationship(role)}`, interactionId === 'strict' ? 'danger' : 'good');

    renderEventLog();
    updateAllPanels();
    renderCrewOverlay();
  }

  // ---- Game Flow ----

  function startNewRun() {
    GameState.init();
    const weeklyConfig = buildWeeklyMutatorConfig();
    if (weeklyMutatorEnabled) {
      GameState.applyWeeklyMutator({ ...weeklyConfig, enabled: true });
    } else {
      GameState.applyWeeklyMutator({ enabled: false, weekKey: '', seed: '', modifiers: [] });
    }
    crisisQueue = [];
    awaitingNextCrisis = false;
    stageTransition = false;
    pendingSecretScenario = null;
    pendingDeathScene = null;
    downtimeActive = false;
    downtimeInteractionUsed = false;
    pendingStageNodeSelection = false;
    selectedStageNode = null;
    stageSeedPayload = null;
    bufferedDirectedPayload = null;
    directorBufferInFlight = false;
    mapNodeSelectionInFlight = false;
    stageMapNodes = [];
    directorStageToken++;
    deathReportToken++;
    downtimeDialogueToken++;
    storyScenarioToken++;
    clearBlackboxTypewriter();
    forceCloseMapOverlay();
    crewOverlayRole = 'engineer';
    crewOverlayDialogue = '';
    clearDowntimeTimers();
    closeCrewOverlay();
    consequenceChips = [];
    if (consequenceCleanupTimeout) {
      clearTimeout(consequenceCleanupTimeout);
      consequenceCleanupTimeout = null;
    }
    stopIdleChatter();
    stopAmbientLogs();
    stopTimer();
    showGameScreen();
    updateAllPanels();
    clearEventLog();
    renderConsequenceStrip();
    GameState.addLogEntry('Hadal-6 online. Depth: 11,000m. All systems nominal.', 'system');
    GameState.addLogEntry('MISSION BRIEF: Investigate a structured signal from below the trench floor.', 'warning');
    GameState.addLogEntry('Crew brief is incomplete. Your directives decide who lives and what reaches the surface.', 'system');
    captureTimeline('run_start', 'Run Started', 'Emergency response system online.', 'neutral');

    if (weeklyMutatorEnabled) {
      const wm = GameState.getWeeklyMutator();
      GameState.addLogEntry(`WEEKLY MUTATOR ACTIVE [${wm.weekKey} :: ${wm.seed}]`, 'warning');
      (wm.modifiers || []).forEach(mod => {
        GameState.addLogEntry(`Mutator: ${mod.name} — ${mod.desc}`, 'warning');
      });
      pushConsequenceChip('WEEKLY MUTATOR ACTIVE', 'warn');
      captureTimeline(
        'mutator',
        'Weekly Mutator Enabled',
        (wm.modifiers || []).map(mod => mod.name).join(', '),
        'warn'
      );
    }
    renderEventLog();
    startStage();
  }

  function startStage() {
    const s = GameState.get();
    GameState.addLogEntry(`═══ STAGE ${s.stage} BEGIN ═══`, 'system');
    captureTimeline('stage', `Stage ${s.stage} Begin`, 'Monitoring all sectors.', 'neutral');
    renderEventLog();
    generateCrisisQueue();
    beginStageNodeSelection();
  }

  function normalizeStageMapNodes(nodes, stage, hull) {
    const raw = Array.isArray(nodes) ? nodes : [];
    const fallback = CrisisEngine.getFallbackMapNodes(stage, hull);
    const normalizeNode = (node, idx) => {
      if (!node || typeof node !== 'object') return null;
      const type = ['hazard', 'supply', 'anomaly', 'boss'].includes(String(node.type || '').toLowerCase())
        ? String(node.type).toLowerCase()
        : 'hazard';
      const risk = ['low', 'medium', 'high'].includes(String(node.risk || '').toLowerCase())
        ? String(node.risk).toLowerCase()
        : 'medium';
      return {
        id: String(node.id || `node_${idx + 1}`),
        name: String(node.name || `Route ${idx + 1}`),
        type,
        risk
      };
    };

    const normalized = raw.map((node, idx) => normalizeNode(node, idx)).filter(Boolean).slice(0, 3);
    const keyFor = (node) => `${String(node.id)}|${String(node.name).toLowerCase()}|${String(node.type)}`;
    const used = new Set();

    for (let i = 0; i < normalized.length; i++) {
      const key = keyFor(normalized[i]);
      if (used.has(key)) {
        const replacement = fallback.find(candidate => !used.has(keyFor(candidate)));
        normalized[i] = replacement
          ? { ...replacement, id: normalized[i].id || `node_${i + 1}` }
          : { id: `node_${i + 1}`, name: `Route ${i + 1}`, type: 'hazard', risk: 'medium' };
      }
      used.add(keyFor(normalized[i]));
    }

    while (normalized.length < 3) {
      const idx = normalized.length;
      normalized.push({ ...fallback[idx], id: `node_${idx + 1}` });
    }

    const distinctTypes = new Set(normalized.map(node => node.type));
    if (distinctTypes.size < 2 && normalized[2]) {
      const alt = fallback.find(node => node.type !== normalized[0].type) || { name: 'Signal Bloom', type: 'anomaly', risk: 'medium' };
      normalized[2] = { ...alt, id: normalized[2].id };
    }
    return normalized;
  }

  async function beginStageNodeSelection() {
    const s = GameState.get();
    const token = ++directorStageToken;
    pendingStageNodeSelection = true;
    mapNodeSelectionInFlight = false;
    selectedStageNode = null;
    stageSeedPayload = null;
    bufferedDirectedPayload = null;
    directorBufferInFlight = false;
    stageMapNodes = [];

    let nodes;
    try {
      nodes = await director.getMap(getDirectorStateSnapshot());
    } catch {
      nodes = CrisisEngine.getFallbackMapNodes(s.stage, s.hull);
    }
    if (token !== directorStageToken) return;

    stageMapNodes = normalizeStageMapNodes(nodes, s.stage, s.hull);
    GameState.addLogEntry('AI DIRECTOR: Select one navigation node to initiate this stage.', 'system');
    renderEventLog();
    openMapOverlay();
  }

  async function requestStageSeedPayload(node) {
    try {
      const payload = await director.getNextCrisis(getDirectorStateSnapshot(), node);
      if (CrisisEngine.isDirectedCrisisPayload(payload)) {
        return payload;
      }
    } catch {
      // Fall through to deterministic fallback payload.
    }
    return CrisisEngine.getFallbackDirectedCrisis(getDirectorStateSnapshot(), node);
  }

  function applyStageSeedToQueue() {
    const s = GameState.get();
    if (!stageSeedPayload || s.crisisIndex !== 0) return;
    const directed = CrisisEngine.buildDirectedCrisis(stageSeedPayload, crisisQueue.slice(0, s.crisisIndex));
    if (directed) {
      crisisQueue[0] = directed;
    }
  }

  async function primeBufferedDirectedCrisis() {
    const s = GameState.get();
    if (pendingStageNodeSelection || !selectedStageNode) return;
    if (s.gameOver || s.crisisIndex >= 4) return;
    if (bufferedDirectedPayload || directorBufferInFlight) return;

    const token = directorStageToken;
    directorBufferInFlight = true;
    try {
      const payload = await director.getNextCrisis(getDirectorStateSnapshot(), selectedStageNode);
      if (token !== directorStageToken) return;
      if (CrisisEngine.isDirectedCrisisPayload(payload)) {
        bufferedDirectedPayload = payload;
      }
    } catch {
      // No-op: queue remains on engine fallback.
    } finally {
      directorBufferInFlight = false;
    }
  }

  function generateCrisisQueue() {
    crisisQueue = [];

    // Consume any scheduled crises that are ready to fire
    const scheduledReady = GameState.consumeReadyScheduledCrises();

    for (let i = 0; i < 5; i++) {
      if (scheduledReady.length > 0) {
        // Inject a scheduled crisis into this slot
        const scheduled = scheduledReady.shift();
        const crisis = CrisisEngine.generateCrisis(
          scheduled.crisisTypeId,
          scheduled.severity || null,
          scheduled.description || null,
          crisisQueue
        );
        crisis.scheduled = true;
        crisis.scheduledSource = scheduled.source;
        crisisQueue.push(crisis);
      } else {
        crisisQueue.push(CrisisEngine.generateCrisis(null, null, null, crisisQueue));
      }
    }

    injectStageBossIntoQueue();
    applyStageSeedToQueue();
  }

  function injectStageBossIntoQueue() {
    const s = GameState.get();
    const stage = s.stage || 1;
    if (stage < 2 || stage > 6) return;

    const scenario = CrisisEngine.getStageBossScenario(stage);
    if (!scenario) return;

    const slot = 2 + ((stage + s.totalCrisesCleared) % 3); // slot 2-4
    const localRecent = crisisQueue.slice(0, slot);
    const boss = CrisisEngine.generateStageBossCrisis(stage, localRecent);
    if (!boss) return;

    crisisQueue[slot] = boss;
  }

  function startNextCrisis() {
    const s = GameState.get();
    closeCrewOverlay();

    // Track-based run modifier: Trust >= 9 auto-heals one injured crew before each crisis
    const tracks = GameState.getTracks();
    if (tracks.trust >= 9) {
      const injuredRole = Object.keys(s.crew).find(role => s.crew[role].status === 'injured');
      if (injuredRole) {
        GameState.healCrew(injuredRole);
        GameState.addLogEntry(`High trust: ${s.crew[injuredRole].name} recovered through crew support.`, 'success');
        pushConsequenceChip(`${s.crew[injuredRole].name} auto-healed`, 'good');
      }
    }

    if (s.gameOver) {
      showGameOverScreen();
      return;
    }

    // Check if stage complete
    if (s.crisisIndex >= 5) {
      // Stage complete
      showStageTransition();
      return;
    }

    if (pendingStageNodeSelection) {
      openMapOverlay();
      return;
    }

    // Stage-level branching story directives (Detroit-style campaign pivots)
    if (s.crisisIndex === 0) {
      const storyScenario = CrisisEngine.getStoryScenarioForStage(s.stage);
      if (storyScenario) {
        showStoryScenario(storyScenario);
        return;
      }
    }

    // Check for pending secret scenarios
    const secrets = GameState.checkSecretScenarios();
    if (secrets.length > 0 && !pendingSecretScenario) {
      pendingSecretScenario = secrets[0];
      if (pendingSecretScenario !== 'fileZero') {
        showSecretScreen(pendingSecretScenario);
        return;
      }
    }

    let crisis = crisisQueue[s.crisisIndex];
    if (!crisis) return;

    if (
      s.crisisIndex > 0 &&
      selectedStageNode &&
      bufferedDirectedPayload &&
      !crisis.stageBoss &&
      !crisis.scheduled
    ) {
      const prevType = crisisQueue[s.crisisIndex - 1] && crisisQueue[s.crisisIndex - 1].type
        ? crisisQueue[s.crisisIndex - 1].type.id
        : null;
      const isRepeat = prevType && String(bufferedDirectedPayload.typeId) === String(prevType);
      if (isRepeat) {
        GameState.addLogEntry('AI DIRECTOR: diversity guard skipped repeated crisis profile.', 'system');
        bufferedDirectedPayload = null;
      } else {
        const directed = CrisisEngine.buildDirectedCrisis(
          bufferedDirectedPayload,
          crisisQueue.slice(0, s.crisisIndex)
        );
        if (directed) {
          crisis = directed;
          crisisQueue[s.crisisIndex] = directed;
          GameState.addLogEntry('AI DIRECTOR: Incoming crisis profile adjusted from route telemetry.', 'system');
        }
        bufferedDirectedPayload = null;
      }
    }

    const reinforcedGlassTrigger = crisis.reinforcedGlassAutoRepair || (
      crisis.type &&
      crisis.type.id === 'pressure_rupture' &&
      GameState.hasUpgrade('reinforced_glass') &&
      GameState.consumeStageBreachAutoRepair(s.stage)
    );
    if (reinforcedGlassTrigger) {
      crisis.reinforcedGlassAutoRepair = true;
      GameState.addLogEntry('Reinforced Glass auto-repaired the first hull breach this stage.', 'success');
      pushConsequenceChip('REINFORCED GLASS AUTO-REPAIR', 'good');
      captureTimeline('upgrade', 'Reinforced Glass Triggered', 'First hull breach auto-resolved.', 'good');
      GameState.recordCrisisCleared(false);
      GameState.advanceCrisisIndex();
      applyStageBossClearReward(crisis);
      updateAllPanels();
      renderEventLog();
      setTimeout(() => proceedAfterCrisis(), 450);
      return;
    }

    // Apply action locks
    CrisisEngine.applyActionLocks(crisis);

    GameState.setActiveCrisis(crisis);
    renderCrisis(crisis);
    updateAllPanels();
    startTimer();

    playSonarPing();
    triggerSonarAnimation();

    GameState.addLogEntry(`Crisis detected: ${crisis.name} — ${crisis.zone} [${crisis.severity}]`, 'warning');
    if (crisis.stageBoss) {
      GameState.addLogEntry(`MINI-BOSS ENCOUNTER: ${crisis.name}. High-damage chain event detected.`, 'warning');
      pushConsequenceChip('MINI-BOSS ENCOUNTER', 'warn');
      captureTimeline('boss', `Mini-Boss: ${crisis.name}`, `Stage ${s.stage} high-drama encounter`, 'warn');
    }
    if (crisis.complication) {
      GameState.addLogEntry(`Complication: ${crisis.complication.text}`, 'warning');
    }

    const infectedRole = GameState.getInfectedRole();
    if (infectedRole && s.crew[infectedRole] && s.crew[infectedRole].status !== 'dead' && Math.random() < 0.25) {
      const clueByRole = {
        engineer: 'CHEN: "I already ran this diagnostic. Why is the checksum different now?"',
        medic: 'OKAFOR: "Baseline vitals drifted for five seconds, then returned. That should not happen."',
        security: 'VASQUEZ: "Security feed logged me on Deck 7. I never left command."',
        systems: 'KIMURA: "The comm buffer just played my voice before I spoke."'
      };
      const clue = clueByRole[infectedRole];
      if (clue) {
        GameState.addLogEntry(clue, 'crew');
      }
    }

    renderEventLog();
    primeBufferedDirectedCrisis();
  }

  function showStageTransition() {
    const s = GameState.get();
    stageTransition = true;

    const prevStage = s.stage;
    const clearedCount = s.crisesCleared;
    const failedCount = 5 - clearedCount;

    // Check if enough crises cleared to advance (need 4/5)
    if (clearedCount < 4) {
      // Apply hull penalty for each unresolved beyond the first allowed skip
      const extraFails = failedCount - 1; // 1 skip is "free" (damage already applied)
      if (extraFails > 0) {
        GameState.modifyHull(-15 * extraFails);
        GameState.addLogEntry(`Too many crises unresolved. Additional hull damage: -${15 * extraFails}%`, 'damage');
      }
    }

    if (s.gameOver) {
      showGameOverScreen();
      return;
    }

    // Campaign ending after stage 6 clears.
    if (prevStage >= 6) {
      GameState.completeStage();
      // Drill bonuses still apply on final stage
      const drillFinal = GameState.getTrack('drill');
      if (drillFinal >= 9) {
        GameState.modifyPower(12);
        s.repairKits += 1;
        s.medPacks += 1;
      } else if (drillFinal >= 7) {
        GameState.modifyPower(8);
        s.repairKits += 1;
      }
      resolveCampaignEnding();
      return;
    }

    // Complete the stage (heals injured, increments stage number)
    GameState.completeStage();

    // Track-based run modifier: Drill bonuses on stage clear
    const drillOnClear = GameState.getTrack('drill');
    if (drillOnClear >= 9) {
      GameState.modifyPower(12);
      s.repairKits += 1;
      s.medPacks += 1;
      GameState.addLogEntry('Elite drill protocol: +12% Power, +1 Repair Kit, +1 Med Pack on stage clear.', 'success');
      pushConsequenceChip('Elite drill! +12 pwr +1 kit +1 med', 'good');
    } else if (drillOnClear >= 7) {
      GameState.modifyPower(8);
      s.repairKits += 1;
      GameState.addLogEntry('Drill efficiency: +8% Power, +1 Repair Kit on stage clear.', 'success');
      pushConsequenceChip('Drill bonus +8 pwr +1 kit', 'good');
    }

    // Set the stage overlay number
    els.stageNumber.textContent = s.stage;

    // Render narrative lines from STAGE_TRANSITIONS
    const transition = STAGE_TRANSITIONS[s.stage] || STAGE_TRANSITIONS[6]; // fallback to last
    if (transition && els.stageNarrative) {
      els.stageNarrative.innerHTML = transition.lines.map(line =>
        `<div class="stage-narrative-line">${line}</div>`
      ).join('');
    }

    // Update subtitle if present
    const subtitleEl = els.stageOverlay.querySelector('.stage-subtitle');
    if (subtitleEl && transition) {
      subtitleEl.textContent = transition.subtitle;
    }

    els.stageOverlay.classList.remove('hidden');

    GameState.addLogEntry(`\u2550\u2550\u2550 STAGE ${prevStage} COMPLETE \u2014 ${clearedCount}/5 crises resolved \u2550\u2550\u2550`, 'system');
    if (clearedCount >= 4) {
      GameState.addLogEntry('Injured crew treated. Entering next phase.', 'success');
    } else {
      GameState.addLogEntry('Station integrity compromised. Pressing forward despite losses.', 'warning');
    }
    captureTimeline(
      'stage_clear',
      `Stage ${prevStage} Complete`,
      `${clearedCount}/5 crises resolved`,
      clearedCount >= 4 ? 'good' : 'warn'
    );
    renderEventLog();

    // Prepare next stage
    generateCrisisQueue();
    updateAllPanels();
  }

  function continueFromStageOverlay() {
    if (els.stageOverlay.classList.contains('hidden')) return;
    els.stageOverlay.classList.add('hidden');
    stageTransition = false;
    if (GameState.isGameOver()) {
      showGameOverScreen();
      return;
    }
    beginStageNodeSelection();
  }

  function resolveCampaignEnding() {
    const tracks = GameState.getTracks();
    const crewAlive = GameState.getAliveCrewCount();
    let ending = 'Campaign complete: Hadal-6 survived long enough to make history.';

    if (GameState.hasFlag('ending_ascent')) {
      ending = crewAlive >= 3
        ? 'Campaign complete: Emergency ascent succeeded. Most of the crew made it back.'
        : 'Campaign complete: Ascent succeeded, but the station paid for it in blood.';
    } else if (GameState.hasFlag('ending_extraction')) {
      ending = tracks.drill >= 8
        ? 'Campaign complete: Extraction objective achieved. Surface command never confirmed receipt.'
        : 'Campaign complete: Partial extraction complete. Data secured, at significant cost.';
    } else if (GameState.hasFlag('ending_communion') || tracks.signal >= 8) {
      ending = 'Campaign complete: Channel Zero opened. Hadal-6 no longer follows surface doctrine.';
    } else if (tracks.trust >= tracks.drill && tracks.trust >= tracks.signal) {
      ending = 'Campaign complete: Crew-first doctrine prevailed. Lives preserved over full mission completion.';
    } else if (tracks.drill >= tracks.signal) {
      ending = 'Campaign complete: Mission-first doctrine prevailed. Discovery came before safety.';
    } else {
      ending = 'Campaign complete: Signal doctrine prevailed. The station changed, and so did command.';
    }

    GameState.addLogEntry('FINAL DIRECTIVE EXECUTED.', 'warning');
    captureTimeline('ending', 'Final Directive', ending, 'warn');
    GameState.triggerGameOver(ending);
    showGameOverScreen();
  }

  function maybeTriggerNearMissMoment() {
    const s = GameState.get();
    if (s.gameOver) return;
    if (s.hull > 5) return;
    if (GameState.hasFlag('near_miss_hyped')) return;

    GameState.setFlag('near_miss_hyped', true);
    GameState.modifyPower(6);
    s.medPacks += 1;
    GameState.addLogEntry('NEAR-MISS SURVIVAL — Hull held at critical threshold. Crew response spikes.', 'success');
    pushConsequenceChip('NEAR-MISS CLUTCH', 'good');
    pushConsequenceChip('+6 POWER +1 MED', 'good');
    captureTimeline('near_miss', 'Near-Miss Survival', `Hull stabilized at ${s.hull}%.`, 'good');
  }

  function emitStrongDecisionReward(action, result, crisis) {
    if (!result || !result.resolved || result.crewInjured || result.crewKilled) return;

    const lowStrain = (action.hullCost + action.powerCost + action.oxygenCost) <= 10 && !action.supplyCost;
    const trustPositive = action.trackNudge && action.trackNudge.trust > 0;
    const gambleWin = action.gamble ? result.gambleSuccess === true : true;
    if (!gambleWin) return;

    if (!lowStrain && !trustPositive && !result.jackpot) return;

    const s = GameState.get();
    let bonusLabel = '';
    if (s.hull <= 55) {
      GameState.modifyHull(3);
      bonusLabel = 'Smart call +3 Hull';
    } else {
      GameState.modifyPower(4);
      bonusLabel = 'Smart call +4 Power';
    }
    GameState.addLogEntry(`Decision quality spike: ${bonusLabel}.`, 'success');
    pushConsequenceChip(bonusLabel.toUpperCase(), 'good');
  }

  function applyStageBossClearReward(crisis) {
    if (!crisis || !crisis.stageBoss || !crisis.stageBossReward) return;
    const reward = crisis.stageBossReward;
    const s = GameState.get();
    const chips = [];

    if (typeof reward.hull === 'number') {
      GameState.modifyHull(reward.hull);
      chips.push(`${reward.hull > 0 ? '+' : ''}${reward.hull} Hull`);
    }
    if (typeof reward.power === 'number') {
      GameState.modifyPower(reward.power);
      chips.push(`${reward.power > 0 ? '+' : ''}${reward.power} Power`);
    }
    if (typeof reward.repairKits === 'number') {
      s.repairKits += reward.repairKits;
      chips.push(`${reward.repairKits > 0 ? '+' : ''}${reward.repairKits} Kit`);
    }
    if (typeof reward.medPacks === 'number') {
      s.medPacks += reward.medPacks;
      chips.push(`${reward.medPacks > 0 ? '+' : ''}${reward.medPacks} Med`);
    }
    if (chips.length > 0) {
      GameState.addLogEntry(`Mini-boss cleared: ${chips.join(', ')}.`, 'success');
      pushConsequenceChip(`BOSS CLEAR ${chips.join(' ')}`, 'good');
      captureTimeline('boss_clear', `Boss Cleared: ${crisis.name}`, chips.join(', '), 'good');
    }
  }

  function executeAction(actionIndex, opts = {}) {
    const s = GameState.get();
    if (!s.activeCrisis || s.gameOver) return;

    const crisis = s.activeCrisis;
    const action = crisis.actions[actionIndex];
    if (!action || !action.available || action.locked) {
      playAlertSound();
      return;
    }
    if (!opts.skipHesitation && isActionHesitating(actionIndex)) {
      return;
    }

    if (shouldApplyHesitation(action, { ...opts, actionIndex })) {
      if (!opts.skipHesitation && action.executionGate && action.executionGate.mode === 'hold') {
        startHesitation(actionIndex, action, () => {});
        return;
      }
      startHesitation(actionIndex, action, () => {
        executeAction(actionIndex, { ...opts, skipHesitation: true });
      });
      return;
    }

    if (!opts.bypassGate && action.executionGate) {
      const mode = action.executionGate.mode || 'tap';
      if (mode === 'hold') {
        const btn = els.actionButtons ? els.actionButtons.querySelector(`.action-btn[data-action="${actionIndex}"]`) : null;
        startHoldGate(actionIndex, btn, !!opts.holdViaKey, opts.holdKey || action.key);
        return;
      }
      if (mode === 'key_sequence' || mode === 'grid_calibration') {
        if (startManualOverride(actionIndex, action.executionGate)) {
          return;
        }
      }
    }

    const tracksBefore = GameState.getTracks();
    const mutinyBefore = GameState.getMutinyRisk();
    const infectedBefore = GameState.getInfectedRole();
    const arcFlagsBefore = {
      whispers: GameState.hasFlag('mutiny_whispers'),
      fullBreak: GameState.hasFlag('mutiny_full_break'),
      shared: GameState.hasFlag('mutiny_shared_control'),
      impostorPurged: GameState.hasFlag('impostor_purged_correctly'),
      wrongPurge: GameState.hasFlag('impostor_wrong_purge'),
      impostorIntegrated: GameState.hasFlag('impostor_integrated')
    };
    const suppliesBefore = {
      repairKits: s.repairKits,
      medPacks: s.medPacks,
      oxygenCanisters: s.oxygenCanisters
    };

    const result = CrisisEngine.resolveAction(crisis, actionIndex, opts);

    // Show assignment dialogue if action used a crew role
    if (action.roleRequired && action.available && !result.countermanded && !result.trustRefusal) {
      showAssignmentDialogue(action.roleRequired);
    }

    if (result.countermanded) {
      GameState.addLogEntry(result.message, 'damage');
      renderEventLog();
      updateAllPanels();
      triggerScreenFlicker();
      playAlertSound();
      return;
    }

    // Trust refusal — crew refused the order but crisis continues
    if (result.trustRefusal) {
      GameState.addLogEntry(result.message, 'warning');
      renderEventLog();
      updateAllPanels();
      triggerScreenFlicker();
      playAlertSound();
      return;
    }

    if (result.gateFailed) {
      GameState.addLogEntry(result.message, 'warning');
      if (result.gateMode === 'key_sequence') {
        GameState.addLogEntry('System Backfire: all active crew suffered neural feedback (-5 health).', 'damage');
      }
      if (result.crewKilled) {
        GameState.addLogEntry(`${s.crew[result.crewKilled].name} did not survive the override backfire.`, 'crew');
        pendingDeathScene = result.crewKilled;
      }
      emitTrackConsequences(tracksBefore, GameState.getTracks());
      emitMutinyConsequences(mutinyBefore, GameState.getMutinyRisk());
      emitSupplyConsequences(suppliesBefore, {
        repairKits: s.repairKits,
        medPacks: s.medPacks,
        oxygenCanisters: s.oxygenCanisters
      });
      renderEventLog();
      updateAllPanels();
      triggerScreenFlicker();
      pushConsequenceChip('FUMBLE — PARTIAL COSTS', 'danger');
      playFailureGroan();
      if (s.gameOver) {
        showGameOverScreen();
      }
      return;
    }

    stopTimer();

    if (opts.gateSucceeded && (opts.gateMode === 'key_sequence' || opts.gateMode === 'grid_calibration')) {
      GameState.modifyPower(5, 'manual_override');
      const bonusStreak = GameState.incrementCrisisStreak();
      pushConsequenceChip('MANUAL OVERRIDE +5 POWER', 'good');
      pushConsequenceChip(`OVERRIDE STREAK +1 (x${bonusStreak})`, 'good');
    }

    // Log result
    GameState.addLogEntry(result.message, result.resolved ? 'success' : 'system');
    if (result.crewInjured) {
      GameState.addLogEntry(`${s.crew[result.crewInjured].name} is injured and unavailable for next crisis.`, 'crew');
      showInjuryDialogue(result.crewInjured);
    }
    if (result.crewKilled) {
      GameState.addLogEntry(`${s.crew[result.crewKilled].name} was lost. The station mourns.`, 'crew');
      pendingDeathScene = result.crewKilled;
    }
    if (result.jackpot) {
      pushConsequenceChip(result.jackpot.label || 'JACKPOT', 'good');
      GameState.addLogEntry(result.jackpot.message || 'High-risk action produced a major upside.', 'success');
    }
    if (result.clutchSaved) {
      pushConsequenceChip('CLUTCH SAVE', 'good');
    }

    emitStrongDecisionReward(action, result, crisis);
    captureTimeline(
      'choice',
      `${crisis.name} :: ${action.label}`,
      result.message,
      result.crewKilled ? 'danger' : (result.crewInjured ? 'warn' : 'good')
    );

    // Momentum system: clean crisis resolutions build streak and occasional power bonus.
    if (result.resolved) {
      if (result.crewInjured || result.crewKilled) {
        // Streak shield: absorb one momentum break per run
        if (GameState.hasUpgrade('streak_shield') && !s._streakShieldUsed) {
          s._streakShieldUsed = true;
          pushConsequenceChip('Streak shield absorbed!', 'good');
          const streak = GameState.incrementCrisisStreak();
          pushConsequenceChip(`Streak x${streak}`, 'good');
        } else {
          GameState.resetCrisisStreak();
          pushConsequenceChip('Momentum broken', 'danger');
        }
      } else {
        const streak = GameState.incrementCrisisStreak();
        pushConsequenceChip(`Streak x${streak}`, 'good');
        maybeReactiveDialogue('streak');
        // Streak milestone rewards (escalating)
        if (streak === 3) {
          GameState.modifyPower(5);
          GameState.addLogEntry('Momentum bonus: +5% Power from sustained response tempo.', 'success');
          pushConsequenceChip('Momentum +5% power', 'good');
        } else if (streak === 5) {
          GameState.modifyPower(8);
          s.repairKits += 1;
          GameState.addLogEntry('Momentum surge: +8% Power, +1 Repair Kit. The crew is in sync.', 'success');
          pushConsequenceChip('Surge! +8% power +1 kit', 'good');
        } else if (streak === 7) {
          GameState.modifyPower(10);
          s.medPacks += 1;
          GameState.addLogEntry('Momentum peak: +10% Power, +1 Med Pack. Unstoppable coordination.', 'success');
          pushConsequenceChip('Peak! +10% power +1 med', 'good');
        } else if (streak >= 10 && streak % 5 === 0) {
          GameState.modifyPower(15);
          s.repairKits += 1;
          s.medPacks += 1;
          GameState.addLogEntry(`Legendary streak x${streak}: +15% Power, +1 Kit, +1 Med Pack.`, 'success');
          pushConsequenceChip(`Legendary x${streak}!`, 'good');
        } else if (streak > 0 && streak % 3 === 0) {
          GameState.modifyPower(5);
          GameState.addLogEntry('Momentum bonus: +5% Power from sustained response tempo.', 'success');
          pushConsequenceChip('Momentum +5% power', 'good');
        }
      }
    }

    const tracksAfter = GameState.getTracks();
    emitTrackConsequences(tracksBefore, tracksAfter);
    emitMutinyConsequences(mutinyBefore, GameState.getMutinyRisk());
    emitSupplyConsequences(suppliesBefore, {
      repairKits: s.repairKits,
      medPacks: s.medPacks,
      oxygenCanisters: s.oxygenCanisters
    });
    emitArcFlagConsequences(infectedBefore, arcFlagsBefore);

    maybeReactiveDialogue('postAction', result);
    renderEventLog();
    playSuccessChime();

    if (result.resolved || result.success) {
      // Crisis resolved
      crisis.resolved = true;
      els.crisisPanel.classList.remove('glitch-effect'); // Remove in case it was glitching

      // REWARD CHIP — always show a positive chip on resolution
      const resolutionFlavors = [
        'Crisis contained', 'Station holds', 'Threat neutralized',
        'Crisis averted', 'Situation stable', 'All clear'
      ];
      const flavor = resolutionFlavors[Math.floor(Math.random() * resolutionFlavors.length)];
      pushConsequenceChip(flavor, 'good');

      // Check perfect clear
      const perfResult = GameState.checkPerfectClear();
      GameState.recordCrisisCleared(perfResult.isPerfect);
      GameState.advanceCrisisIndex();

      applyStageBossClearReward(crisis);
      maybeTriggerNearMissMoment();

      // Perfect clear bonus: award small Abyssal Data mid-run
      if (perfResult.isPerfect) {
        pushConsequenceChip('Perfect clear! +1 data', 'good');
        GameState.addLogEntry('Perfect crisis response — Abyssal Data fragment recovered.', 'success');
      } else if (GameState.hasFlag('crisis_imperfect_choice')) {
        pushConsequenceChip('MESSY CLEAR - NO BONUS', 'damage');
        GameState.addLogEntry('Imperfect crisis resolution. Perfect response bonus forfeited.', 'warning');
      }

      updateAllPanels();
      renderCrisisResolved();

      if (s.gameOver) {
        showGameOverScreen();
        return;
      }

      if (perfResult.rewards.length > 0) {
        showRewardsOverlay(perfResult);
      } else {
        setTimeout(() => proceedAfterCrisis(), 800);
      }
    } else {
      updateAllPanels();
    }
  }

  function handleCrisisTimeout() {
    const s = GameState.get();
    if (!s.activeCrisis) return;

    stopTimer();

    const result = CrisisEngine.resolveCrisisTimeout(s.activeCrisis);
    // Streak shield: absorb timeout momentum break once per run
    if (GameState.hasUpgrade('streak_shield') && !s._streakShieldUsed) {
      s._streakShieldUsed = true;
      pushConsequenceChip('Streak shield absorbed!', 'good');
    } else {
      GameState.resetCrisisStreak();
      pushConsequenceChip('Crisis timeout - momentum reset', 'danger');
    }

    GameState.addLogEntry('CRISIS UNRESOLVED — ' + result.message, 'damage');
    if (result.crewInjured) {
      GameState.addLogEntry(`${s.crew[result.crewInjured].name} was injured in the aftermath.`, 'crew');
      showInjuryDialogue(result.crewInjured);
    }
    if (result.crewKilled) {
      GameState.addLogEntry(`${s.crew[result.crewKilled].name} did not survive. The station mourns.`, 'crew');
      pendingDeathScene = result.crewKilled;
    }
    captureTimeline('timeout', `${s.activeCrisis.name} timed out`, result.message, 'danger');
    maybeTriggerNearMissMoment();

    s.consecutiveNoInjury = 0;
    // Timeout counts as skipping — hull penalty applied by timeout damage already
    // Advance crisis index (does NOT count as cleared)
    GameState.advanceCrisisIndex();

    renderEventLog();
    updateAllPanels();
    triggerScreenFlicker();
    playFailureGroan();

    if (s.gameOver) {
      showGameOverScreen();
      return;
    }

    els.crisisPanel.classList.add('glitch-effect');
    setTimeout(() => {
        els.crisisPanel.classList.remove('glitch-effect');
        proceedAfterCrisis();
    }, 1200);
  }

  function proceedAfterCrisis() {
    GameState.clearActiveCrisis();
    const s = GameState.get();

    // Tick locked crew (decrements per-crisis countdowns)
    GameState.tickLockedCrewPerCrisis();
    // Delayed echoes mature on crisis cadence (2-4 crises after seeding)
    GameState.tickDelayedEchoes();
    resolveReadyDelayedEchoes();

    if (s.gameOver) {
      showGameOverScreen();
      return;
    }

    // If a crew member died, show the death scene first
    if (pendingDeathScene) {
      showDeathScene(pendingDeathScene);
      // The death continue button will call resumeAfterDeath()
      return;
    }

    // Insert downtime between crises (not before first crisis, not during stage transitions)
    if (s.crisisIndex > 0 && s.crisisIndex < 5 && !stageTransition) {
      const downtimeDuration = 8000 + Math.floor(Math.random() * 7000); // 8-15 seconds
      startDowntime(downtimeDuration, () => {
        startNextCrisis();
      });
      return;
    }

    startNextCrisis();
  }

  function resumeAfterDeath() {
    const s = GameState.get();

    if (s.gameOver) {
      showGameOverScreen();
      return;
    }

    // After death scene, still insert downtime before next crisis
    if (s.crisisIndex > 0 && s.crisisIndex < 5 && !stageTransition) {
      const downtimeDuration = 10000 + Math.floor(Math.random() * 5000); // 10-15s after death
      startDowntime(downtimeDuration, () => {
        startNextCrisis();
      });
      return;
    }

    startNextCrisis();
  }

  // ---- Perfect Clear Crew Voice Lines ----

  const PERFECT_CLEAR_VOICES = [
    'CHEN: "That\'s how it\'s done. Clean, efficient. No wasted moves."',
    'OKAFOR: "Everyone\'s accounted for. No injuries. That\'s a rare win down here."',
    'VASQUEZ: "Textbook. If they could see us from the surface, they\'d be impressed."',
    'KIMURA: "All systems green. Perfect resolution. Logging it for the record."',
    'CHEN: "The station holds. We hold. That\'s what matters."',
    'OKAFOR: "Moments like this remind me why I volunteered. We\'re good at this."',
    'VASQUEZ: "Crisis contained, zero casualties. Let\'s keep that streak going."',
    'KIMURA: "Optimal outcome across all parameters. The station owes us one."'
  ];

  function maybeCreateRewardBurst(perfResult) {
    const s = GameState.get();
    if (!s || !perfResult) return null;

    let trigger = false;
    if (perfResult.isPerfect && (s.crisisStreak >= 3 || Math.random() < 0.38)) {
      trigger = true;
    } else if (!perfResult.isPerfect && s.crisisStreak >= 6 && Math.random() < 0.22) {
      trigger = true;
    }
    if (!trigger) return null;

    let label = '';
    if (s.hull <= 60) {
      GameState.modifyHull(4);
      label = '+4 Hull (response burst)';
    } else if (s.power <= 70) {
      GameState.modifyPower(7);
      label = '+7 Power (response burst)';
    } else if (Math.random() < 0.5) {
      s.repairKits += 1;
      label = '+1 Repair Kit (response burst)';
    } else {
      s.medPacks += 1;
      label = '+1 Med Pack (response burst)';
    }

    GameState.addLogEntry(`Reward burst triggered: ${label}.`, 'success');
    pushConsequenceChip(`BURST ${label.replace(/\s*\(.+\)/, '').toUpperCase()}`, 'good');
    return { type: 'bonus', label };
  }

  // ---- Rewards ----

  function showRewardsOverlay(perfResult) {
    const rewardList = (perfResult.rewards || []).slice();
    const burstReward = maybeCreateRewardBurst(perfResult);
    if (burstReward) {
      rewardList.push(burstReward);
    }

    rewardList.forEach(r => {
      if (r.type === 'upgrade' || r.type === 'repairkit' || r.type === 'medpack' || r.type === 'power') {
        pushConsequenceChip(r.label.replace(/\s*\(.+\)\s*/g, ''), 'good');
      }
    });

    if (perfResult.isPerfect) {
      // Full perfect clear overlay
      els.rewardsOverlay.classList.add('perfect-clear-active');

      let html = '<div class="perfect-clear-title">PERFECT CLEAR</div>';
      html += '<div class="perfect-clear-subtitle">ALL OBJECTIVES MET</div>';
      html += '<div class="perfect-divider"></div>';

      rewardList.forEach((r, i) => {
        const typeClass = r.type ? `reward-type-${r.type}` : '';
        const delay = (i + 1) * 150;
        html += `<div class="perfect-reward-item ${typeClass}" style="animation-delay: ${delay}ms">${r.label}</div>`;
      });

      // Check for upgrade reward
      const upgrade = rewardList.find(r => r.type === 'upgrade');
      if (upgrade) {
        const crewUpgrade = CrisisEngine.getRandomCrewUpgrade();
        if (crewUpgrade) {
          const delay = (rewardList.length + 1) * 150;
          html += `<div class="perfect-reward-item reward-type-upgrade" style="animation-delay: ${delay}ms">${crewUpgrade.label}</div>`;
          GameState.addLogEntry(`Crew upgrade: ${crewUpgrade.label}`, 'success');
        }
      }

      html += '<div class="perfect-divider"></div>';

      // Dramatic crew voice line
      const voiceLine = PERFECT_CLEAR_VOICES[Math.floor(Math.random() * PERFECT_CLEAR_VOICES.length)];
      const voiceDelay = (rewardList.length + 2) * 150 + 200;
      html += `<div class="perfect-crew-voice" style="animation-delay: ${voiceDelay}ms">${voiceLine}</div>`;

      els.rewardsList.innerHTML = html;
      GameState.addLogEntry('PERFECT CLEAR — All objectives met.', 'success');
    } else {
      // Standard (non-perfect) rewards
      els.rewardsOverlay.classList.remove('perfect-clear-active');

      els.rewardsList.innerHTML = rewardList.map(r =>
        `<div class="reward-item">${r.label}</div>`
      ).join('');
    }

    els.rewardsOverlay.classList.remove('hidden');
    renderEventLog();
  }

  // ---- Timer ----

  function startTimer() {
    const s = GameState.get();
    if (!s.activeCrisis) return;

    timerPaused = false;
    timerPauseReason = '';

    const crisis = s.activeCrisis;
    const severity = crisis.severity;

    // Only Critical and Cascading get visible countdown timers
    if (severity === 'Critical' || severity === 'Cascading') {
      startCountdownTimer(crisis, s);
    } else {
      // Minor/Serious: no visible countdown, passive resource drain every 30s
      startPassiveDrain(crisis, s);
    }
  }

  function startCountdownTimer(crisis, s) {
    let remaining = crisis.timeLimit;
    const total = crisis.timeLimit;
    activeCountdownRemaining = remaining;
    activeCountdownTotal = total;

    updateTimerDisplay(remaining, total);
    showTimerElements(true);

    timerInterval = setInterval(() => {
      if (timerPaused) return;
      remaining--;
      s.activeCrisisTimer = remaining;
      activeCountdownRemaining = remaining;
      activeCountdownTotal = total;

      updateTimerDisplay(remaining, total);

      // Passive drain: power ticks down during crisis
      if (remaining % 10 === 0) {
        GameState.modifyPower(-1);
        updateStatusPanel();
      }

      // Oxygen drain if below 50%
      if (s.oxygen < 50 && remaining % 15 === 0) {
        GameState.modifyOxygen(-2);
        updateStatusPanel();
      }

      if (remaining <= 10) {
        els.crisisTimer.classList.add('critical');
        if (remaining <= 5) {
          triggerScreenFlicker();
        }
      }

      if (total > 0 && (remaining / total) <= 0.2 && remaining > 0) {
        const overlap = 1
          + (crisis.stageBoss ? 1 : 0)
          + (crisis.complication ? 1 : 0)
          + (crisis.severity === 'Cascading' ? 1 : 0);
        triggerIntenseShake(crisis.severity, overlap);
      }

      if (remaining <= 0) {
        handleCrisisTimeout();
      }
    }, 1000);
  }

  function startPassiveDrain(crisis, s) {
    // Hide timer display for Minor/Serious
    showTimerElements(false);
    els.crisisTimer.textContent = '--:--';
    if (els.crisisTimerBarFull) {
      els.crisisTimerBarFull.style.width = '0%';
    }

    // Passive resource drain every 30 seconds based on crisis type
    passiveDrainInterval = setInterval(() => {
      if (timerPaused) return;
      if (s.gameOver || !s.activeCrisis) {
        clearInterval(passiveDrainInterval);
        passiveDrainInterval = null;
        return;
      }

      // Drain based on crisis zone/type
      let drainType = 'hull';
      let drainAmount = 3;

      if (crisis.zone === 'Life Support') {
        drainType = 'oxygen';
        drainAmount = 5;
      } else if (crisis.zone === 'Engine Bay') {
        drainType = 'power';
        drainAmount = 5;
      } else if (crisis.zone === 'Drill Bay') {
        drainType = 'hull';
        drainAmount = 4;
      } else {
        drainType = 'power';
        drainAmount = 3;
      }

      if (drainType === 'hull') GameState.modifyHull(-drainAmount);
      else if (drainType === 'power') GameState.modifyPower(-drainAmount);
      else if (drainType === 'oxygen') GameState.modifyOxygen(-drainAmount);

      GameState.addLogEntry(`Unresolved crisis draining resources: -${drainAmount} ${drainType}`, 'warning');
      renderEventLog();
      updateStatusPanel();

      if (s.gameOver) {
        showGameOverScreen();
      }
    }, 30000);
  }

  function showTimerElements(visible) {
    const timerContainer = els.crisisTimer.closest('.timer-container');
    const timerBarFull = els.crisisTimerBarFull ? els.crisisTimerBarFull.closest('.timer-bar-full') : null;

    if (timerContainer) {
      timerContainer.style.display = visible ? '' : 'none';
    }
    if (timerBarFull) {
      timerBarFull.style.display = visible ? '' : 'none';
    }
  }

  function stopTimer() {
    if (timerInterval) {
      clearInterval(timerInterval);
      timerInterval = null;
    }
    if (passiveDrainInterval) {
      clearInterval(passiveDrainInterval);
      passiveDrainInterval = null;
    }
    timerPaused = false;
    timerPauseReason = '';
    activeCountdownRemaining = 0;
    activeCountdownTotal = 0;
    stopShake();
    if (activeHoldGate) {
      if (activeHoldGate.rafId) cancelAnimationFrame(activeHoldGate.rafId);
      if (activeHoldGate.buttonEl) {
        activeHoldGate.buttonEl.classList.remove('holding');
        activeHoldGate.buttonEl.style.removeProperty('--hold-progress');
      }
      activeHoldGate = null;
    }
    if (activeOverrideMiniGame) {
      const shouldResume = activeOverrideMiniGame.shouldPause;
      if (activeOverrideMiniGame.rafId) cancelAnimationFrame(activeOverrideMiniGame.rafId);
      activeOverrideMiniGame = null;
      if (els.overrideOverlay) els.overrideOverlay.classList.add('hidden');
      if (shouldResume) resumeCrisisTimer('manual_override_cancel');
    }
  }

  function pauseCrisisTimer(reason = 'manual_override') {
    timerPaused = true;
    timerPauseReason = reason;
    window.dispatchEvent(new CustomEvent('dz:timer-control', { detail: { paused: true, reason } }));
  }

  function resumeCrisisTimer(reason = 'manual_override') {
    timerPaused = false;
    timerPauseReason = '';
    window.dispatchEvent(new CustomEvent('dz:timer-control', { detail: { paused: false, reason } }));
  }

  function updateTimerDisplay(remaining, total) {
    const mins = Math.floor(remaining / 60);
    const secs = remaining % 60;
    els.crisisTimer.textContent = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    const pct = (remaining / total) * 100;
    els.crisisTimerBar.style.width = pct + '%';

    if (pct < 25) {
      els.crisisTimerBar.className = 'timer-bar-fill critical';
    } else if (pct < 50) {
      els.crisisTimerBar.className = 'timer-bar-fill warning';
    } else {
      els.crisisTimerBar.className = 'timer-bar-fill';
    }

    // Full-width timer bar below crisis title
    if (els.crisisTimerBarFull) {
      els.crisisTimerBarFull.style.width = pct + '%';
      if (remaining <= 10) {
        els.crisisTimerBarFull.className = 'timer-bar-full-fill timer-critical';
      } else if (pct < 40) {
        els.crisisTimerBarFull.className = 'timer-bar-full-fill timer-warning';
      } else {
        els.crisisTimerBarFull.className = 'timer-bar-full-fill';
      }
    }
  }

  // ---- Rendering ----

  function updateAllPanels() {
    updateStatusPanel();
    updateCrewPanel();
    updateSuppliesPanel();
    updateTrackIndicators();
    renderEventLog();
    renderConsequenceStrip();
    renderCrewOverlay();
  }

  function updateStatusPanel() {
    const s = GameState.get();

    // Color-shift helper: >60 = cyan, >30 = amber, <=30 = red
    function barClass(value) {
      if (value <= 30) return 'stat-bar-fill bar-red';
      if (value <= 60) return 'stat-bar-fill bar-amber';
      return 'stat-bar-fill bar-cyan';
    }

    els.hullValue.textContent = s.hull + '%';
    els.hullBar.style.width = s.hull + '%';
    els.hullBar.className = barClass(s.hull);

    els.powerValue.textContent = s.power + '%';
    els.powerBar.style.width = s.power + '%';
    els.powerBar.className = barClass(s.power);

    els.oxygenValue.textContent = s.oxygen + '%';
    els.oxygenBar.style.width = s.oxygen + '%';
    els.oxygenBar.className = barClass(s.oxygen);

    // Also color-shift the value text
    function valueColor(value) {
      if (value <= 30) return 'var(--danger)';
      if (value <= 60) return 'var(--warning)';
      return 'var(--primary)';
    }
    els.hullValue.style.color = valueColor(s.hull);
    els.powerValue.style.color = valueColor(s.power);
    els.oxygenValue.style.color = valueColor(s.oxygen);

    els.depthValue.textContent = s.depth.toLocaleString() + 'm';
    els.stageValue.textContent = s.stage;
    els.crisisCount.textContent = `${Math.min(s.crisisIndex + 1, 5)}/5`;
    if (els.streakValue) {
      els.streakValue.textContent = s.crisisStreak;
    }

    // Hull critical flash
    if (s.hull <= 25) {
      document.body.classList.add('hull-critical');
    } else {
      document.body.classList.remove('hull-critical');
    }

    updateAdaptiveAudio();
  }

  function updateCrewPanel() {
    const s = GameState.get();
    const trust = s.tracks ? s.tracks.trust : 5;
    const signal = s.tracks ? s.tracks.signal : 5;
    const roles = ['engineer', 'medic', 'security', 'systems'];
    els.crewList.innerHTML = roles.map(role => {
      const crew = s.crew[role];
      const info = GameState.CREW_ROLES[role];
      const isDead = crew.status === 'dead';
      const isCritical = crew.status === 'critical';
      const isInjured = crew.status === 'injured';

      // Status badge
      let statusBadge;
      if (isDead) {
        statusBadge = '<span class="crew-status crew-status-kia">KIA</span>';
      } else if (isCritical) {
        statusBadge = '<span class="crew-status crew-status-critical">CRIT</span>';
      } else if (isInjured) {
        statusBadge = '<span class="crew-status crew-status-injured">INJ</span>';
      } else {
        statusBadge = '<span class="crew-status crew-status-ok">OK</span>';
      }

      // Health bar class
      let healthClass = 'health-high';
      if (isDead) healthClass = 'health-dead';
      else if (crew.health <= 30) healthClass = 'health-low';
      else if (crew.health <= 60) healthClass = 'health-mid';

      // Upgrade dots
      const upgradeDots = crew.upgrades.length > 0 ? '<span class="crew-upgrades">' + '&#9670;'.repeat(crew.upgrades.length) + '</span>' : '';
      const rel = GameState.getRelationship(role);
      const relMini = `<span class="crew-rel-mini">REL ${rel}</span>`;

      // Name styling
      const nameClass = isDead ? 'crew-name kia' : 'crew-name';
      let mood = 'STEADY';
      let moodClass = 'steady';
      if (isDead) {
        mood = 'KIA';
        moodClass = 'panicked';
      } else if (crew.status === 'critical' || trust <= 2) {
        mood = 'PANICKED';
        moodClass = 'panicked';
      } else if (crew.status === 'injured' || signal >= 8) {
        mood = 'FRAYED';
        moodClass = 'frayed';
      } else if (trust >= 8 && crew.status === 'active') {
        mood = 'FOCUSED';
        moodClass = 'focused';
      }

      return `<div class="crew-row status-${crew.status}" data-role="${role}" onclick="window.__depthZeroOpenCrew('${role}')">
        <div class="crew-row-top">
          <span class="crew-role">${info.shortName}</span>
          <span class="${nameClass}">${crew.name}</span>
          ${statusBadge}
          <span class="crew-mood ${moodClass}">${mood}</span>
          ${relMini}
          ${upgradeDots}
        </div>
        <div class="crew-health-bar"><div class="crew-health-fill ${healthClass}" style="width:${crew.health}%"></div></div>
        <div class="crew-personality">${isDead ? 'KIA — ' + info.personality : info.personality}</div>
      </div>`;
    }).join('');
  }

  function updateSuppliesPanel() {
    const s = GameState.get();
    els.repairKits.textContent = s.repairKits;
    els.medPacks.textContent = s.medPacks;
    els.oxygenCanisters.textContent = s.oxygenCanisters;
  }

  function updateTrackIndicators() {
    const tracks = GameState.getTracks();

    ['trust', 'drill', 'signal'].forEach(track => {
      const val = tracks[track];
      const pipsEl = document.getElementById('track-' + track);
      const valueEl = document.getElementById('track-' + track + '-value');

      if (!pipsEl || !valueEl) return;

      valueEl.textContent = val;

      // Color the value based on extremes
      if (val <= 2) {
        valueEl.className = 'track-value track-low';
      } else if (val >= 8) {
        valueEl.className = 'track-value track-high';
      } else {
        valueEl.className = 'track-value';
      }

      // Render pip indicators (10 pips)
      let pipsHtml = '';
      for (let i = 0; i < 10; i++) {
        const filled = i < val;
        let pipClass = 'track-pip';
        if (filled) {
          if (track === 'trust') pipClass += ' pip-trust';
          else if (track === 'drill') pipClass += ' pip-drill';
          else if (track === 'signal') pipClass += ' pip-signal';
        }
        pipsHtml += `<span class="${pipClass}"></span>`;
      }
      pipsEl.innerHTML = pipsHtml;
    });
  }

  function renderCrisis(crisis) {
    els.crisisName.textContent = crisis.name;

    // Show [COMPROMISED] tag on zone if applicable
    if (crisis.compromised) {
      const level = crisis.compromiseLevel || 1;
      const tag = level >= 2 ? 'SEVERELY COMPROMISED' : 'COMPROMISED';
      els.crisisZone.innerHTML = `${crisis.zone} <span class="zone-compromised level-${level}">[${tag}]</span>`;
    } else {
      els.crisisZone.textContent = crisis.zone;
    }

    els.crisisSeverity.textContent = crisis.severity;
    els.crisisSeverity.className = 'severity severity-' + crisis.severity.toLowerCase();

    // Typewriter effect for crisis description
    els.crisisDesc.textContent = '';
    let i = 0;
    function typeWriter() {
      if (i < crisis.description.length) {
        els.crisisDesc.textContent += crisis.description.charAt(i);
        i++;
        setTimeout(typeWriter, 15); // Adjust typing speed here
      }
    }
    typeWriter();

    if (els.crisisForecast) {
      els.crisisForecast.textContent = '';
      els.crisisForecast.classList.add('hidden');
    }

    // Signal anomaly visual indicator
    if (crisis.signalAnomaly) {
      els.crisisPanel.classList.add('signal-anomaly');
    } else {
      els.crisisPanel.classList.remove('signal-anomaly');
    }

    if (crisis.complication) {
      els.crisisComplication.textContent = crisis.complication.text;
      els.crisisComplication.classList.remove('hidden');
    } else {
      els.crisisComplication.classList.add('hidden');
    }

    els.crisisTimer.classList.remove('critical');
    els.crisisPanel.classList.remove('resolved', 'failed');
    els.crisisPanel.classList.add('active');

    // Render action buttons
    renderActions(crisis);
    maybeReactiveDialogue('crisisStart', { crisis });
  }

  function renderActions(crisis) {
    const s = GameState.get();
    els.actionButtons.innerHTML = crisis.actions.map((action, i) => {
      let classes = 'action-btn';
      let disabled = '';
      let lockLabel = '';

      // All buttons look identical — no risk-level color differentiation

      if (action.locked) {
        classes += ' locked';
        disabled = 'disabled';
        lockLabel = ' [LOCKED]';
      } else if (!action.available) {
        classes += ' unavailable';
        disabled = 'disabled';
        if (action.lockedReason) {
          lockLabel = ` [${action.lockedReason}]`;
        } else {
          lockLabel = action.roleRequired ? ` [${GameState.CREW_ROLES[action.roleRequired].shortName} unavailable]` : '';
        }
      }

      const roleTag = action.roleName ? `<span class="action-role">[${action.roleName}]</span>` : '';
      const actionIntel = getActionIntel(action, crisis, s.stage);
      const sublabel = actionIntel ? `<span class="action-sublabel">${actionIntel}</span>` : '';
      const gateMode = action.executionGate && action.executionGate.mode ? action.executionGate.mode : 'tap';
      const gateTag = gateMode !== 'tap' ? `<span class="action-gate-tag">${gateMode.replace('_', ' ').toUpperCase()}</span>` : '';

      return `<button type="button" class="${classes}" ${disabled} data-action="${i}" data-gate="${gateMode}">
        <span class="action-key">${action.key}</span>
        <span class="action-label">${action.label}</span>
        ${sublabel}
        ${gateTag}
        ${roleTag}${lockLabel}
      </button>`;
    }).join('');

    els.actionButtons.querySelectorAll('.action-btn[data-action]').forEach(btn => {
      const idx = parseInt(btn.getAttribute('data-action'), 10);
      const action = crisis.actions[idx];
      if (!action || btn.disabled) return;

      if (action.executionGate && action.executionGate.mode === 'hold') {
        btn.addEventListener('mousedown', (e) => {
          e.preventDefault();
          executeAction(idx, { holdViaKey: false });
        });
        btn.addEventListener('mouseup', () => {
          if (activeHoldGate && !activeHoldGate.viaKey && activeHoldGate.actionIndex === idx) {
            releaseHoldGate(false);
          }
        });
        btn.addEventListener('mouseleave', () => {
          if (activeHoldGate && !activeHoldGate.viaKey && activeHoldGate.actionIndex === idx) {
            releaseHoldGate(false);
          }
        });
      } else {
        btn.addEventListener('click', () => executeAction(idx));
      }
    });
  }

  function getActionIntel(action, crisis, stage) {
    if (stage <= 1) {
      return action.sublabel || '';
    }

    const deterministicNoise = (crisis.id.length + action.index + stage) % 4;
    if (stage >= 4 && deterministicNoise === 0) {
      return 'Telemetry scrambled. Outcome confidence low.';
    }

    if (action.gamble) {
      return 'Conflicting simulations. High-variance result expected.';
    }

    const hints = [];
    const immediateStrain = action.hullCost + action.powerCost + action.oxygenCost;

    if (immediateStrain === 0 && !action.supplyCost) {
      hints.push('Low immediate strain');
    } else if (immediateStrain <= 10) {
      hints.push('Moderate systems strain');
    } else {
      hints.push('High systems strain');
    }

    if (action.supplyCost) {
      hints.push('Consumes limited supplies');
    }
    if (action.injuryChance >= 20) {
      hints.push('Crew safety uncertain');
    }
    if (action.compromiseZone || action.scheduleCrisis || action.delayedEcho) {
      hints.push('Delayed consequences likely');
    }
    if (action.trackNudge && (action.trackNudge.trust < 0 || action.trackNudge.drill > 0 || action.trackNudge.signal > 0)) {
      hints.push('May shift crew behavior');
    }

    return hints.slice(0, 2).join(' • ');
  }

  function getEffectiveTiming(baseMs) {
    const s = GameState.get();
    let ms = Math.max(250, baseMs || 0);
    if (GameState.hasUpgrade('adrenaline_shots') && s.hull < 20) {
      ms = Math.max(250, Math.floor(ms * 0.75));
    }
    return ms;
  }

  function isActionHesitating(actionIndex) {
    const btn = els.actionButtons ? els.actionButtons.querySelector(`.action-btn[data-action="${actionIndex}"]`) : null;
    return !!(btn && btn.classList.contains('refusal-delay'));
  }

  function shouldApplyHesitation(action, opts = {}) {
    if (!action || !action.roleRequired) return false;
    if (opts.skipHesitation) return false;
    if (opts.gateFailed) return false;
    if (isActionHesitating(opts.actionIndex)) return false;
    const trust = GameState.getTrack('trust');
    return trust < 3;
  }

  function startHesitation(actionIndex, action, continuation) {
    const btn = els.actionButtons ? els.actionButtons.querySelector(`.action-btn[data-action="${actionIndex}"]`) : null;
    const baseMs = 1500;
    const waitMs = getEffectiveTiming(baseMs);
    if (btn) {
      btn.classList.add('refusal-delay');
      btn.disabled = true;
    }
    window.dispatchEvent(new CustomEvent('dz:action-gate', {
      detail: {
        phase: 'hesitation_start',
        crisisId: GameState.get().activeCrisis ? GameState.get().activeCrisis.id : null,
        actionIndex,
        mode: 'hesitation'
      }
    }));
    setTimeout(() => {
      if (btn) {
        btn.classList.remove('refusal-delay');
        btn.disabled = false;
      }
      window.dispatchEvent(new CustomEvent('dz:action-gate', {
        detail: {
          phase: 'hesitation_end',
          crisisId: GameState.get().activeCrisis ? GameState.get().activeCrisis.id : null,
          actionIndex,
          mode: 'hesitation',
          success: true
        }
      }));
      continuation();
    }, waitMs);
  }

  function handleActionKeyPress(actionIndex, key) {
    const s = GameState.get();
    if (!s.activeCrisis || !s.activeCrisis.actions[actionIndex]) return;
    const action = s.activeCrisis.actions[actionIndex];
    if (!action || !action.available || action.locked) return;

    if (action.executionGate && action.executionGate.mode === 'hold') {
      executeAction(actionIndex, { holdViaKey: true, holdKey: key });
      return;
    }
    executeAction(actionIndex);
  }

  function startHoldGate(actionIndex, buttonEl, viaKey = false, key = null) {
    const s = GameState.get();
    const crisis = s.activeCrisis;
    if (!crisis) return;
    const action = crisis.actions[actionIndex];
    if (!action || !action.executionGate || action.executionGate.mode !== 'hold') return;
    if (activeOverrideMiniGame || activeHoldGate) return;

    const holdMs = getEffectiveTiming(action.executionGate.holdMs || 3000);
    activeHoldGate = {
      actionIndex,
      buttonEl,
      viaKey,
      key,
      holdMs,
      startAt: performance.now(),
      rafId: null,
      completed: false
    };

    if (buttonEl) {
      buttonEl.classList.add('holding');
      buttonEl.style.setProperty('--hold-progress', '0');
    }

    window.dispatchEvent(new CustomEvent('dz:action-gate', {
      detail: {
        phase: 'start',
        crisisId: crisis.id,
        actionIndex,
        mode: 'hold'
      }
    }));

    const tick = (now) => {
      if (!activeHoldGate || activeHoldGate.completed) return;
      const elapsed = now - activeHoldGate.startAt;
      const progress = Math.max(0, Math.min(1, elapsed / holdMs));
      if (activeHoldGate.buttonEl) {
        activeHoldGate.buttonEl.style.setProperty('--hold-progress', progress.toFixed(3));
      }
      window.dispatchEvent(new CustomEvent('dz:action-gate', {
        detail: {
          phase: 'progress',
          crisisId: crisis.id,
          actionIndex,
          mode: 'hold',
          progress
        }
      }));
      if (progress >= 1) {
        completeHoldGate();
        return;
      }
      activeHoldGate.rafId = requestAnimationFrame(tick);
    };
    activeHoldGate.rafId = requestAnimationFrame(tick);
  }

  function completeHoldGate() {
    if (!activeHoldGate) return;
    const { actionIndex, buttonEl } = activeHoldGate;
    if (activeHoldGate.rafId) cancelAnimationFrame(activeHoldGate.rafId);
    activeHoldGate.completed = true;
    if (buttonEl) {
      buttonEl.classList.remove('holding');
      buttonEl.style.removeProperty('--hold-progress');
    }
    const crisis = GameState.get().activeCrisis;
    window.dispatchEvent(new CustomEvent('dz:action-gate', {
      detail: {
        phase: 'success',
        crisisId: crisis ? crisis.id : null,
        actionIndex,
        mode: 'hold',
        success: true
      }
    }));
    GameState.recordOverrideStat('hold', true);
    activeHoldGate = null;
    executeAction(actionIndex, { bypassGate: true, gateSucceeded: true, gateMode: 'hold' });
  }

  function releaseHoldGate(isForcedFailure = false) {
    if (!activeHoldGate) return;
    const { actionIndex, buttonEl, completed, rafId } = activeHoldGate;
    if (rafId) cancelAnimationFrame(rafId);
    if (buttonEl) {
      buttonEl.classList.remove('holding');
      buttonEl.style.removeProperty('--hold-progress');
    }
    const crisis = GameState.get().activeCrisis;
    if (!completed || isForcedFailure) {
      window.dispatchEvent(new CustomEvent('dz:action-gate', {
        detail: {
          phase: 'fail',
          crisisId: crisis ? crisis.id : null,
          actionIndex,
          mode: 'hold',
          success: false
        }
      }));
      GameState.recordOverrideStat('hold', false);
      activeHoldGate = null;
      executeAction(actionIndex, { bypassGate: true, gateFailed: true, gateMode: 'hold', skipHesitation: true });
      return;
    }
    activeHoldGate = null;
  }

  function buildOverrideSequence(count = 5) {
    const tokens = ['X', 'B', 'Y', 'A'];
    const seq = [];
    for (let i = 0; i < count; i++) {
      seq.push(tokens[Math.floor(Math.random() * tokens.length)]);
    }
    return seq;
  }

  function startManualOverride(actionIndex, gate) {
    if (!gate || gate.mode === 'tap') return false;
    if (!els.overrideOverlay) return false;
    if (activeOverrideMiniGame) return true;

    const s = GameState.get();
    const crisis = s.activeCrisis;
    if (!crisis) return false;

    const baseMs = gate.mode === 'grid_calibration' ? (gate.miniGameMs || 2000) : (gate.miniGameMs || 3000);
    const totalMs = getEffectiveTiming(baseMs + (GameState.hasUpgrade('neural_link') ? 1000 : 0));
    const shouldPause = gate.pauseMainTimer !== false;
    if (shouldPause) pauseCrisisTimer('manual_override');

    activeOverrideMiniGame = {
      mode: gate.mode,
      actionIndex,
      crisisId: crisis.id,
      totalMs,
      endAt: performance.now() + totalMs,
      rafId: null,
      shouldPause,
      sequence: [],
      entered: [],
      targets: new Set(),
      clicked: new Set()
    };

    els.overrideOverlay.classList.remove('hidden');
    els.overrideGrid.innerHTML = '';
    els.overrideSequence.textContent = '';
    els.overrideSubtitle.textContent = '';

    if (gate.mode === 'key_sequence') {
      const keyCount = gate.keyCount || 5;
      activeOverrideMiniGame.sequence = buildOverrideSequence(keyCount);
      els.overrideTitle.textContent = 'SYSTEMS DECRYPTION';
      els.overrideSubtitle.textContent = 'Type the sequence before timeout';
      els.overrideSequence.textContent = activeOverrideMiniGame.sequence.join('-');
    } else if (gate.mode === 'grid_calibration') {
      els.overrideTitle.textContent = 'GRID CALIBRATION';
      els.overrideSubtitle.textContent = 'Click the 3 red zones before timeout';
      const pool = [0, 1, 2, 3, 4, 5, 6, 7, 8];
      while (activeOverrideMiniGame.targets.size < 3 && pool.length > 0) {
        const idx = Math.floor(Math.random() * pool.length);
        const pick = pool.splice(idx, 1)[0];
        activeOverrideMiniGame.targets.add(pick);
      }
      for (let i = 0; i < 9; i++) {
        const cell = document.createElement('button');
        cell.type = 'button';
        cell.className = 'override-grid-cell';
        if (activeOverrideMiniGame.targets.has(i)) cell.classList.add('target');
        cell.textContent = '';
        cell.addEventListener('click', () => {
          if (!activeOverrideMiniGame || activeOverrideMiniGame.mode !== 'grid_calibration') return;
          if (activeOverrideMiniGame.targets.has(i)) {
            activeOverrideMiniGame.clicked.add(i);
            cell.classList.add('hit');
            if (activeOverrideMiniGame.clicked.size >= activeOverrideMiniGame.targets.size) {
              finishManualOverride(true);
            }
          } else {
            finishManualOverride(false);
          }
        });
        els.overrideGrid.appendChild(cell);
      }
    } else {
      activeOverrideMiniGame = null;
      if (shouldPause) resumeCrisisTimer('manual_override');
      els.overrideOverlay.classList.add('hidden');
      return false;
    }

    window.dispatchEvent(new CustomEvent('dz:action-gate', {
      detail: {
        phase: 'start',
        crisisId: crisis.id,
        actionIndex,
        mode: gate.mode
      }
    }));

    const tick = (now) => {
      if (!activeOverrideMiniGame) return;
      const remainMs = Math.max(0, activeOverrideMiniGame.endAt - now);
      els.overrideTimer.textContent = `${(remainMs / 1000).toFixed(2)}s`;
      window.dispatchEvent(new CustomEvent('dz:action-gate', {
        detail: {
          phase: 'progress',
          crisisId: activeOverrideMiniGame.crisisId,
          actionIndex: activeOverrideMiniGame.actionIndex,
          mode: activeOverrideMiniGame.mode,
          progress: 1 - (remainMs / activeOverrideMiniGame.totalMs)
        }
      }));
      if (remainMs <= 0) {
        finishManualOverride(false);
        return;
      }
      activeOverrideMiniGame.rafId = requestAnimationFrame(tick);
    };
    activeOverrideMiniGame.rafId = requestAnimationFrame(tick);
    return true;
  }

  function handleOverrideKeydown(e) {
    if (!activeOverrideMiniGame) return;
    if (activeOverrideMiniGame.mode !== 'key_sequence') return;

    const key = String(e.key || '').toUpperCase();
    if (!['A', 'B', 'X', 'Y'].includes(key)) return;
    e.preventDefault();
    activeOverrideMiniGame.entered.push(key);
    els.overrideSubtitle.textContent = activeOverrideMiniGame.entered.join('-');

    const expected = activeOverrideMiniGame.sequence[activeOverrideMiniGame.entered.length - 1];
    if (key !== expected) {
      finishManualOverride(false);
      return;
    }
    if (activeOverrideMiniGame.entered.length >= activeOverrideMiniGame.sequence.length) {
      finishManualOverride(true);
    }
  }

  function finishManualOverride(success) {
    if (!activeOverrideMiniGame) return;
    const game = activeOverrideMiniGame;
    if (game.rafId) cancelAnimationFrame(game.rafId);
    activeOverrideMiniGame = null;
    els.overrideOverlay.classList.add('hidden');
    els.overrideGrid.innerHTML = '';
    els.overrideSequence.textContent = '';
    els.overrideSubtitle.textContent = '';
    els.overrideTimer.textContent = '';
    if (game.shouldPause) resumeCrisisTimer('manual_override');

    GameState.recordOverrideStat(game.mode === 'key_sequence' ? 'keySequence' : 'grid', !!success);
    window.dispatchEvent(new CustomEvent('dz:action-gate', {
      detail: {
        phase: success ? 'success' : 'fail',
        crisisId: game.crisisId,
        actionIndex: game.actionIndex,
        mode: game.mode,
        success
      }
    }));

    executeAction(game.actionIndex, {
      bypassGate: true,
      gateSucceeded: !!success,
      gateFailed: !success,
      gateMode: game.mode,
      skipHesitation: true
    });
  }

  function renderCrisisResolved() {
    els.crisisPanel.classList.remove('active');
    els.crisisPanel.classList.add('resolved');
    els.crisisName.textContent = 'CRISIS RESOLVED';
    els.actionButtons.innerHTML = '<div class="resolved-msg">Situation contained.</div>';
  }

  function renderEventLog() {
    const s = GameState.get();
    const visibleEntries = s.eventLog.slice(0, 20);
    if (logTypingTimeout) {
      clearTimeout(logTypingTimeout);
      logTypingTimeout = null;
    }

    els.eventLog.innerHTML = visibleEntries.map((entry, index) => {
      const typeClass = entry.type ? `log-${entry.type}` : 'log-system';
      const d = new Date(entry.time);
      const ts = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}:${String(d.getSeconds()).padStart(2, '0')}`;
      
      // We only want to animate the newest entry (index 0)
      if (index === 0) {
        return `<div class="log-entry ${typeClass} typing-effect"><span class="log-timestamp">${ts}</span>&gt; <span></span></div>`;
      } else {
        return `<div class="log-entry ${typeClass}"><span class="log-timestamp">${ts}</span>&gt; ${entry.text}</div>`;
      }
    }).join('');

    // Trigger typing effect for the newest entry
    const newestEntry = els.eventLog.querySelector('.typing-effect span');
    if (newestEntry && visibleEntries.length > 0) {
      let charIndex = 0;
      const textToType = visibleEntries[0].text;
      
      function typeLog() {
        if (!newestEntry.isConnected) return;
        if (charIndex < textToType.length) {
          newestEntry.textContent += textToType.charAt(charIndex);
          charIndex++;
          logTypingTimeout = setTimeout(typeLog, 10);
        } else {
          if (newestEntry.parentElement) {
            newestEntry.parentElement.classList.remove('typing-effect');
          }
          logTypingTimeout = null;
        }
      }
      typeLog();
    }

    // Auto-scroll to top (newest entries are first)
    els.eventLog.scrollTop = 0;
  }

  function clearEventLog() {
    if (logTypingTimeout) {
      clearTimeout(logTypingTimeout);
      logTypingTimeout = null;
    }
    els.eventLog.innerHTML = '';
  }

  // ---- Visual Effects ----

  function triggerScreenFlicker() {
    els.screenFlicker.classList.add('flicker');
    clearTimeout(flickerTimeout);
    flickerTimeout = setTimeout(() => {
      els.screenFlicker.classList.remove('flicker');
    }, 300);
  }

  function triggerSonarAnimation() {
    els.sonarPing.classList.remove('ping');
    void els.sonarPing.offsetWidth; // force reflow
    els.sonarPing.classList.add('ping');

    // Sonar sweep on crisis panel header
    const panelHeader = els.crisisPanel.querySelector('.panel-header');
    if (panelHeader) {
      panelHeader.classList.remove('sonar-active');
      void panelHeader.offsetWidth; // force reflow
      panelHeader.classList.add('sonar-active');
      setTimeout(() => panelHeader.classList.remove('sonar-active'), 1300);
    }
  }

  function triggerIntenseShake(severity, overlap = 1) {
    const sevFactor = severity === 'Cascading' ? 1.45 : (severity === 'Critical' ? 1.2 : 1);
    shakeState.active = true;
    shakeState.intensity = Math.max(shakeState.intensity, sevFactor);
    shakeState.overlap = Math.max(1, overlap || 1);
    shakeState.endAt = Date.now() + 700;

    if (!shakeRaf) {
      const tick = () => {
        if (!shakeState.active || Date.now() > shakeState.endAt || !gameLoopActive) {
          stopShake();
          return;
        }
        const amp = 1.5 * shakeState.intensity * shakeState.overlap;
        const x = (Math.random() * 2 - 1) * amp;
        const y = (Math.random() * 2 - 1) * amp;
        const rot = (Math.random() * 2 - 1) * 0.25 * shakeState.intensity;
        if (els.gameScreen) {
          els.gameScreen.style.transform = `translate3d(${x}px, ${y}px, 0) rotate(${rot}deg)`;
        }
        shakeRaf = requestAnimationFrame(tick);
      };
      shakeRaf = requestAnimationFrame(tick);
    }
  }

  function stopShake() {
    shakeState.active = false;
    shakeState.intensity = 0;
    shakeState.overlap = 1;
    shakeState.endAt = 0;
    if (shakeRaf) {
      cancelAnimationFrame(shakeRaf);
      shakeRaf = null;
    }
    if (els.gameScreen) {
      els.gameScreen.style.transform = '';
    }
  }

  // ---- Expose global action handler ----

  window.__depthZeroAction = function(index) {
    executeAction(index);
  };

  window.__depthZeroOpenCrew = function(role) {
    openCrewOverlay(role);
  };

  // ---- Death Scene ----

  function showDeathScene(role) {
    const info = GameState.CREW_ROLES[role];
    if (!info || !info.dialogue || !info.dialogue.death) return;

    els.deathName.textContent = info.fullName || info.name;
    els.deathRole.textContent = info.name;
    els.deathNarrative.innerHTML = info.dialogue.death.map(line =>
      `<div class="death-narrative-line">${line}</div>`
    ).join('');
    els.deathTrait.textContent = info.trait || '';

    els.deathOverlay.classList.remove('hidden');
  }

  // ---- Crew Assignment Dialogue ----

  function showAssignmentDialogue(role) {
    const info = GameState.CREW_ROLES[role];
    if (!info || !info.dialogue || !info.dialogue.assigned) return;

    const lines = info.dialogue.assigned;
    const line = lines[Math.floor(Math.random() * lines.length)];
    GameState.addLogEntry(line, 'crew');
    renderEventLog();
  }

  function showInjuryDialogue(role) {
    const info = GameState.CREW_ROLES[role];
    if (!info || !info.dialogue || !info.dialogue.injured) return;

    const lines = info.dialogue.injured;
    const line = lines[Math.floor(Math.random() * lines.length)];
    GameState.addLogEntry(line, 'crew');
    renderEventLog();
  }

  function maybeReactiveDialogue(eventType, payload = null) {
    const s = GameState.get();
    if (Math.random() > 0.55) return;

    const pools = [];
    if (eventType === 'crisisStart') {
      pools.push(REACTIVE_DIALOGUE.crisisStart);
    }
    if (s.tracks.trust <= 2) pools.push(REACTIVE_DIALOGUE.lowTrust);
    if (s.tracks.trust >= 8) pools.push(REACTIVE_DIALOGUE.highTrust);
    if (s.tracks.signal >= 7) pools.push(REACTIVE_DIALOGUE.highSignal);
    if (s.tracks.drill >= 7) pools.push(REACTIVE_DIALOGUE.highDrill);
    if (s.unresponsiveActive) pools.push(REACTIVE_DIALOGUE.unresponsive);
    if (payload && (payload.crewInjured || payload.crewKilled)) pools.push(REACTIVE_DIALOGUE.injured);
    if (eventType === 'streak') pools.push(REACTIVE_DIALOGUE.streak);
    if (GameState.getMutinyRisk() >= 4) {
      pools.push([
        'VASQUEZ: "Crew are discussing fallback command chains in private channels."',
        'OKAFOR: "They are no longer arguing about if to resist. They are arguing when."'
      ]);
    }
    if (GameState.getInfectedRole()) {
      pools.push([
        'KIMURA: "Telemetry keeps duplicating one crew signature. The logs disagree on who."',
        'OKAFOR: "Some bloodwork results look copied, not measured."'
      ]);
    }

    if (pools.length === 0) return;
    const pool = pools[Math.floor(Math.random() * pools.length)];
    if (!pool || pool.length === 0) return;
    const line = pool[Math.floor(Math.random() * pool.length)];
    GameState.addLogEntry(line, 'crew');
    renderEventLog();
  }

  function emitTrackConsequences(before, after) {
    ['trust', 'drill', 'signal'].forEach(track => {
      const delta = (after[track] || 0) - (before[track] || 0);
      if (!delta) return;
      const dir = delta > 0 ? '+' : '';
      const type = delta > 0 ? 'good' : (track === 'trust' ? 'danger' : 'warn');
      pushConsequenceChip(`${track.toUpperCase()} ${dir}${delta}`, type);
    });
  }

  function emitMutinyConsequences(before, after) {
    const delta = (after || 0) - (before || 0);
    if (!delta) return;
    const dir = delta > 0 ? '+' : '';
    pushConsequenceChip(`MUTINY RISK ${dir}${delta}`, delta > 0 ? 'danger' : 'good');
  }

  function emitArcFlagConsequences(infectedBefore, flagsBefore) {
    const infectedAfter = GameState.getInfectedRole();
    if (!infectedBefore && infectedAfter) {
      pushConsequenceChip('BIOMETRIC DRIFT', 'warn');
    } else if (infectedBefore && !infectedAfter) {
      pushConsequenceChip('COMPROMISE CLEARED', 'good');
    }

    if (!flagsBefore.whispers && GameState.hasFlag('mutiny_whispers')) {
      pushConsequenceChip('MUTINY WHISPERS', 'warn');
    }
    if (!flagsBefore.fullBreak && GameState.hasFlag('mutiny_full_break')) {
      pushConsequenceChip('MUTINY BREAK', 'danger');
    }
    if (!flagsBefore.shared && GameState.hasFlag('mutiny_shared_control')) {
      pushConsequenceChip('SHARED CONTROL', 'warn');
    }
    if (!flagsBefore.impostorPurged && GameState.hasFlag('impostor_purged_correctly')) {
      pushConsequenceChip('HOST PURGED', 'good');
    }
    if (!flagsBefore.wrongPurge && GameState.hasFlag('impostor_wrong_purge')) {
      pushConsequenceChip('WRONG PURGE', 'danger');
    }
    if (!flagsBefore.impostorIntegrated && GameState.hasFlag('impostor_integrated')) {
      pushConsequenceChip('SIGNAL INTEGRATED', 'warn');
    }
  }

  function emitSupplyConsequences(before, after) {
    const labels = [
      ['repairKits', 'Repair kits'],
      ['medPacks', 'Med packs'],
      ['oxygenCanisters', 'O2 canisters']
    ];
    labels.forEach(([key, label]) => {
      const delta = (after[key] || 0) - (before[key] || 0);
      if (!delta) return;
      const dir = delta > 0 ? '+' : '';
      pushConsequenceChip(`${label} ${dir}${delta}`, delta > 0 ? 'good' : 'warn');
    });
  }

  function handleStatChangeEvent(event) {
    if (!event || !event.detail) return;
    const { stat, delta } = event.detail;
    if (!delta || !stat) return;
    spawnFloatingText(stat, delta);
  }

  function getFloatingAnchor(stat) {
    switch (stat) {
      case 'hull': return els.hullValue || els.hullBar;
      case 'power': return els.powerValue || els.powerBar;
      case 'oxygen': return els.oxygenValue || els.oxygenBar;
      case 'trust': return document.getElementById('track-trust-value') || document.getElementById('track-trust');
      case 'drill': return document.getElementById('track-drill-value') || document.getElementById('track-drill');
      case 'signal': return document.getElementById('track-signal-value') || document.getElementById('track-signal');
      case 'mutinyRisk': return els.consequenceStrip || els.stageValue;
      default: return els.consequenceStrip || els.statusPanel || document.body;
    }
  }

  function spawnFloatingText(stat, delta) {
    const anchor = getFloatingAnchor(stat);
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    const layer = els.floatingLayer || document.body;
    const el = document.createElement('div');
    el.className = `floating-text ${delta > 0 ? 'positive' : 'negative'}`;
    const sign = delta > 0 ? '+' : '';
    const labelMap = {
      hull: 'HULL',
      power: 'POWER',
      oxygen: 'O2',
      trust: 'TRUST',
      drill: 'DRILL',
      signal: 'SIGNAL',
      mutinyRisk: 'MUTINY RISK'
    };
    const label = labelMap[stat] || String(stat).toUpperCase();
    el.textContent = `${label} ${sign}${delta}`;
    el.style.left = `${rect.left + rect.width / 2}px`;
    el.style.top = `${rect.top - 4}px`;
    layer.appendChild(el);

    requestAnimationFrame(() => {
      el.classList.add('animate');
    });
    setTimeout(() => {
      el.remove();
    }, 700);
  }

  function resolveReadyDelayedEchoes() {
    const ready = GameState.consumeReadyDelayedEchoes();
    if (!ready || ready.length === 0) return;

    ready.forEach(echo => {
      const payload = echo.payload || {};
      const effects = payload.effects || {};
      const beforeTracks = GameState.getTracks();
      const beforeMutiny = GameState.getMutinyRisk();
      const s = GameState.get();
      const beforeSupplies = {
        repairKits: s.repairKits,
        medPacks: s.medPacks,
        oxygenCanisters: s.oxygenCanisters
      };

      if (typeof effects.hull === 'number') GameState.modifyHull(effects.hull);
      if (typeof effects.power === 'number') GameState.modifyPower(effects.power);
      if (typeof effects.oxygen === 'number') GameState.modifyOxygen(effects.oxygen);

      if (effects.track) {
        if (typeof effects.track.trust === 'number') GameState.modifyTrack('trust', effects.track.trust);
        if (typeof effects.track.drill === 'number') GameState.modifyTrack('drill', effects.track.drill);
        if (typeof effects.track.signal === 'number') GameState.modifyTrack('signal', effects.track.signal);
      }
      if (typeof effects.mutinyRisk === 'number') GameState.modifyMutinyRisk(effects.mutinyRisk);

      if (typeof effects.repairKits === 'number') s.repairKits = Math.max(0, s.repairKits + effects.repairKits);
      if (typeof effects.medPacks === 'number') s.medPacks = Math.max(0, s.medPacks + effects.medPacks);
      if (typeof effects.oxygenCanisters === 'number') s.oxygenCanisters = Math.max(0, s.oxygenCanisters + effects.oxygenCanisters);

      if (Array.isArray(effects.flags)) {
        effects.flags.forEach(flag => GameState.setFlag(flag, true));
      }
      if (effects.schedule && effects.schedule.crisisTypeId) {
        GameState.scheduleCrisis(
          effects.schedule.crisisTypeId,
          typeof effects.schedule.stagesFromNow === 'number' ? effects.schedule.stagesFromNow : 1,
          effects.schedule.severity || null,
          'delayed_echo',
          effects.schedule.description || null
        );
      }

      const chip = payload.chip || `ECHO: ${(payload.label || 'DEFERRED IMPACT').toUpperCase()}`;
      pushConsequenceChip(chip, 'warn');
      GameState.addLogEntry(payload.log || `Delayed consequence resolved: ${payload.label || 'Deferred impact'}.`, 'warning');
      captureTimeline('echo', payload.label || 'Delayed Echo', payload.log || 'Deferred consequence resolved.', 'warn');

      emitTrackConsequences(beforeTracks, GameState.getTracks());
      emitMutinyConsequences(beforeMutiny, GameState.getMutinyRisk());
      emitSupplyConsequences(beforeSupplies, {
        repairKits: s.repairKits,
        medPacks: s.medPacks,
        oxygenCanisters: s.oxygenCanisters
      });
    });

    renderEventLog();
    updateAllPanels();
  }

  function pushConsequenceChip(text, type = 'warn') {
    consequenceChips.unshift({ text, type, time: Date.now() });
    if (consequenceChips.length > 4) {
      consequenceChips = consequenceChips.slice(0, 4);
    }
    renderConsequenceStrip();

    if (consequenceCleanupTimeout) {
      clearTimeout(consequenceCleanupTimeout);
    }
    consequenceCleanupTimeout = setTimeout(() => {
      const now = Date.now();
      consequenceChips = consequenceChips.filter(c => now - c.time < 10000);
      renderConsequenceStrip();
    }, 1200);
  }

  function renderConsequenceStrip() {
    if (!els.consequenceStrip) return;
    if (consequenceChips.length === 0) {
      els.consequenceStrip.innerHTML = '';
      return;
    }
    els.consequenceStrip.innerHTML = consequenceChips.map(c =>
      `<span class="consequence-chip ${c.type}">${c.text}</span>`
    ).join('');
  }

  // ---- Idle Chatter & Downtime ----

  function startIdleChatter(dialogueToken = downtimeDialogueToken) {
    stopIdleChatter();
    idleChatterInterval = setInterval(() => {
      const s = GameState.get();
      if (s.gameOver || !downtimeActive) {
        stopIdleChatter();
        return;
      }

      // Pick a random alive crew member
      const aliveRoles = Object.keys(s.crew).filter(r => s.crew[r].status !== 'dead');
      if (aliveRoles.length === 0) return;

      const role = aliveRoles[Math.floor(Math.random() * aliveRoles.length)];
      const info = GameState.CREW_ROLES[role];
      if (!info || !info.dialogue || !info.dialogue.idle) return;

      if (Math.random() < 0.33) {
        void maybeEmitAIDialogueLine('downtime', role, 'idle_checkin', dialogueToken);
        return;
      }

      const lines = info.dialogue.idle;
      const line = lines[Math.floor(Math.random() * lines.length)];
      GameState.addLogEntry(line, 'crew');
      renderEventLog();
    }, 90000); // 90 seconds
  }

  function stopIdleChatter() {
    if (idleChatterInterval) {
      clearInterval(idleChatterInterval);
      idleChatterInterval = null;
    }
  }

  function setDowntimeTimer(fn, delayMs) {
    const id = setTimeout(() => {
      downtimeTimers = downtimeTimers.filter(t => t !== id);
      fn();
    }, delayMs);
    downtimeTimers.push(id);
    return id;
  }

  function clearDowntimeTimers() {
    downtimeTimers.forEach(id => clearTimeout(id));
    downtimeTimers = [];
  }

  function queueDowntimeConversations(durationMs, dialogueToken = downtimeDialogueToken) {
    const s = GameState.get();
    const candidates = DOWNTIME_REACTIVE_LINES.filter(item => item.when(s));
    if (candidates.length > 0) {
      const count = Math.min(2, candidates.length);
      for (let i = 0; i < count; i++) {
        const line = candidates[Math.floor(Math.random() * candidates.length)];
        const delay = 1200 + (i * 2600) + Math.floor(Math.random() * 900);
        if (delay >= durationMs - 700) continue;
        setDowntimeTimer(() => {
          if (!downtimeActive) return;
          GameState.addLogEntry(line.text, line.type || 'crew');
          renderEventLog();
        }, delay);
      }
    }

    if (Math.random() < 0.45) {
      const aiDelay = 1500 + Math.floor(Math.random() * 1600);
      if (aiDelay < durationMs - 700) {
        setDowntimeTimer(() => {
          if (!downtimeActive) return;
          void maybeEmitAIDialogueLine('downtime', null, 'reactive_checkin', dialogueToken);
        }, aiDelay);
      }
    }

    if (s.tracks && s.tracks.trust <= 2 && GameState.getMutinyRisk() >= 4 && Math.random() < 0.4) {
      setDowntimeTimer(() => {
        if (!downtimeActive) return;
        GameState.modifyMutinyRisk(1);
        GameState.setFlag('mutiny_whispers', true);
        GameState.addLogEntry('Internal chatter spikes: crew discussing alternate command failsafes.', 'warning');
        pushConsequenceChip('MUTINY RISK +1', 'danger');
        renderEventLog();
      }, 3800);
    }
  }

  function maybeTriggerDowntimeMicroChoice(durationMs) {
    if (Math.random() > 0.42) return;
    if (durationMs < 9000) return;

    const s = GameState.get();
    const available = DOWNTIME_MICRO_EVENTS.filter(evt => !evt.condition || evt.condition(s));
    if (available.length === 0) return;
    const event = available[Math.floor(Math.random() * available.length)];

    const triggerIn = 2000 + Math.floor(Math.random() * 2500);
    if (triggerIn > durationMs - 2500) return;

    setDowntimeTimer(() => {
      if (!downtimeActive) return;
      showDowntimeMicroChoice(event);
    }, triggerIn);
  }

  function showDowntimeMicroChoice(event) {
    if (!downtimeActive || !event) return;
    if (!els.secretScreen || !els.secretTitle || !els.secretNarrative || !els.secretChoices) return;

    els.secretTitle.textContent = `[DOWNTIME] ${event.name}`;
    els.secretNarrative.innerHTML = event.narrative.map(line =>
      line === '' ? '<br>' : `<div class="secret-line">${line}</div>`
    ).join('');
    els.secretChoices.innerHTML = '';

    event.choices.forEach(choice => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'action-btn';
      btn.textContent = choice.label;
      btn.addEventListener('click', () => {
        applyDowntimeEffects(choice.effects || {});
        if (choice.text) {
          GameState.addLogEntry(choice.text, 'system');
        }
        captureTimeline('downtime', choice.label, choice.text || event.name, 'neutral');
        els.secretScreen.classList.add('hidden');
        showGameScreen();
        updateAllPanels();
      });
      els.secretChoices.appendChild(btn);
    });

    els.gameScreen.classList.add('hidden');
    els.secretScreen.classList.remove('hidden');
  }

  function applyDowntimeEffects(effects) {
    const beforeTracks = GameState.getTracks();
    const beforeMutiny = GameState.getMutinyRisk();
    const beforeRel = GameState.getRelationships();

    if (effects.track) {
      if (effects.track.trust) GameState.modifyTrack('trust', effects.track.trust);
      if (effects.track.drill) GameState.modifyTrack('drill', effects.track.drill);
      if (effects.track.signal) GameState.modifyTrack('signal', effects.track.signal);
    }

    if (effects.relationship) {
      Object.keys(effects.relationship).forEach(role => {
        GameState.modifyRelationship(role, effects.relationship[role]);
      });
    }

    if (typeof effects.mutinyRisk === 'number') {
      GameState.modifyMutinyRisk(effects.mutinyRisk);
    }

    if (effects.schedule && effects.schedule.crisisTypeId) {
      GameState.scheduleCrisis(
        effects.schedule.crisisTypeId,
        typeof effects.schedule.stagesFromNow === 'number' ? effects.schedule.stagesFromNow : 1,
        effects.schedule.severity || null,
        'downtime_micro_choice',
        effects.schedule.description || null
      );
    }

    emitTrackConsequences(beforeTracks, GameState.getTracks());
    emitMutinyConsequences(beforeMutiny, GameState.getMutinyRisk());

    const relAfter = GameState.getRelationships();
    Object.keys(relAfter).forEach(role => {
      const delta = (relAfter[role] || 0) - (beforeRel[role] || 0);
      if (!delta) return;
      const dir = delta > 0 ? '+' : '';
      pushConsequenceChip(`REL ${GameState.CREW_ROLES[role].shortName} ${dir}${delta}`, delta > 0 ? 'good' : 'danger');
    });
  }

  function renderStandbyForecast() {
    if (!els.crisisForecast) return;
    const s = GameState.get();
    const previewRecent = crisisQueue.slice(0, Math.min(s.crisisIndex + 2, crisisQueue.length));
    const tease = CrisisEngine.getForecastTease(previewRecent);
    const likely = tease && Array.isArray(tease.likely) ? tease.likely : [];
    const wildcard = tease ? tease.wildcard : null;

    if (likely.length === 0 && !wildcard) {
      els.crisisForecast.classList.add('hidden');
      els.crisisForecast.textContent = '';
      return;
    }

    const likelyText = likely.map(l => l.hint).join(' • ');
    const wildcardText = wildcard ? ` | Wildcard: ${wildcard.hint}` : '';
    els.crisisForecast.textContent = `Forecast: ${likelyText}${wildcardText}`;
    els.crisisForecast.classList.remove('hidden');
  }

  function startDowntime(durationMs, callback) {
    downtimeActive = true;
    downtimeInteractionUsed = false;
    const dialogueToken = ++downtimeDialogueToken;
    clearDowntimeTimers();
    startIdleChatter(dialogueToken);
    startAmbientLogs();
    queueDowntimeConversations(durationMs, dialogueToken);
    maybeTriggerDowntimeMicroChoice(durationMs);

    // Track-based run modifier: Drill >= 7 gives bonus power regen during downtime
    const drillTrack = GameState.getTrack('drill');
    if (drillTrack >= 7) {
      const powerBonus = drillTrack >= 9 ? 8 : 5;
      GameState.modifyPower(powerBonus);
      GameState.addLogEntry(`Drill efficiency: +${powerBonus}% power recovered during standby.`, 'success');
      pushConsequenceChip(`Drill bonus +${powerBonus}% power`, 'good');
    }

    // Show "standby" state in crisis panel
    els.crisisName.textContent = 'STANDBY';
    els.crisisSeverity.textContent = '\u2014';
    els.crisisSeverity.className = 'severity';
    els.crisisDesc.textContent = 'No active threats. Monitoring all sectors.';
    els.crisisComplication.classList.add('hidden');
    els.crisisPanel.classList.remove('active', 'resolved', 'failed');
    showTimerElements(false);
    els.crisisTimer.textContent = '--:--';
    els.actionButtons.innerHTML = '<div class="resolved-msg" style="color: var(--text-dim)">Awaiting crisis event...</div>';
    renderStandbyForecast();

    setDowntimeTimer(() => {
      if (!downtimeActive) return;
      // If a downtime event overlay is open, wait until it is closed.
      if (els.secretScreen && !els.secretScreen.classList.contains('hidden')) {
        setDowntimeTimer(() => {
          if (!downtimeActive) return;
          if (els.secretScreen && !els.secretScreen.classList.contains('hidden')) {
            setDowntimeTimer(() => {
              if (!downtimeActive) return;
              downtimeActive = false;
              stopIdleChatter();
              stopAmbientLogs();
              clearDowntimeTimers();
              if (callback) callback();
            }, 700);
            return;
          }
          downtimeActive = false;
          stopIdleChatter();
          stopAmbientLogs();
          clearDowntimeTimers();
          if (callback) callback();
        }, 700);
        return;
      }
      downtimeActive = false;
      stopIdleChatter();
      stopAmbientLogs();
      clearDowntimeTimers();
      if (callback) callback();
    }, durationMs);
  }

  // ---- Ambient Atmospheric Logs (Section 5) ----

  function startAmbientLogs() {
    stopAmbientLogs();
    // Fire one ambient line after a short delay, then every 60s
    ambientLogInterval = setInterval(() => {
      const s = GameState.get();
      if (s.gameOver || !downtimeActive) {
        stopAmbientLogs();
        return;
      }

      const line = AMBIENT_LINES[Math.floor(Math.random() * AMBIENT_LINES.length)];
      GameState.addLogEntry(line.text, line.type);
      renderEventLog();
    }, 60000);

    // Also fire one quickly (after 5-15s) during downtime for immediate atmosphere
    setTimeout(() => {
      const s = GameState.get();
      if (!s.gameOver && downtimeActive) {
        const line = AMBIENT_LINES[Math.floor(Math.random() * AMBIENT_LINES.length)];
        GameState.addLogEntry(line.text, line.type);
        renderEventLog();
      }
    }, 5000 + Math.floor(Math.random() * 10000));
  }

  function stopAmbientLogs() {
    if (ambientLogInterval) {
      clearInterval(ambientLogInterval);
      ambientLogInterval = null;
    }
  }

  // ---- Station Map ----

  function setMapOverlayVisible(visible) {
    if (!els.mapOverlay) return;
    els.mapOverlay.classList.toggle('hidden', !visible);
    document.body.classList.toggle('map-overlay-open', !!visible);
  }

  function forceCloseMapOverlay() {
    setMapOverlayVisible(false);
  }

  function openMapOverlay() {
    const s = GameState.get();
    if (!s.runActive || s.gameOver || els.gameScreen.classList.contains('hidden')) return;
    if (els.secretScreen && !els.secretScreen.classList.contains('hidden')) return;
    setMapOverlayVisible(true);
    renderMapOverlay();
  }

  function closeMapOverlay() {
    if (pendingStageNodeSelection || mapNodeSelectionInFlight) {
      GameState.addLogEntry('Route selection required before stage operations can begin.', 'warning');
      renderEventLog();
      return;
    }
    setMapOverlayVisible(false);
  }

  async function handleMapNodeSelect(nodeId) {
    if (!pendingStageNodeSelection) return;
    if (mapNodeSelectionInFlight) return;
    const node = (stageMapNodes || []).find(entry => entry.id === nodeId);
    if (!node) return;

    mapNodeSelectionInFlight = true;
    selectedStageNode = node;
    renderMapOverlay();
    try {
      stageSeedPayload = await requestStageSeedPayload(node);
    } catch {
      stageSeedPayload = CrisisEngine.getFallbackDirectedCrisis(getDirectorStateSnapshot(), node);
    } finally {
      pendingStageNodeSelection = false;
      mapNodeSelectionInFlight = false;
    }

    captureTimeline('map_node', `Node Selected: ${node.name}`, `${node.type.toUpperCase()} / ${node.risk.toUpperCase()}`, node.risk === 'high' ? 'warn' : 'neutral');
    GameState.addLogEntry(`NAV ROUTE LOCKED: ${node.name} [${node.type.toUpperCase()} / ${node.risk.toUpperCase()}]`, 'system');
    pushConsequenceChip(`ROUTE ${node.name.toUpperCase()}`, node.risk === 'high' ? 'warn' : 'good');

    generateCrisisQueue();
    closeMapOverlay();
    updateAllPanels();
    renderEventLog();
    startNextCrisis();
  }

  function renderMapOverlay() {
    const s = GameState.get();
    const zones = ['Control Room', 'Engine Bay', 'Medical Wing', 'Security Deck', 'Life Support', 'Drill Bay', 'Comms Tower'];
    const compromised = GameState.getCompromisedZones();

    els.mapZonesList.innerHTML = zones.map(zone => {
      const comp = compromised[zone];
      const isCompromised = !!comp;
      const statusText = isCompromised ? comp.label : 'NOMINAL';
      const cssClass = isCompromised ? (comp.level >= 2 ? 'compromised warning' : 'compromised') : '';
      return `
        <div class="map-zone-item ${cssClass}">
          <div class="map-zone-info">
            <span class="map-zone-name">${zone}</span>
            <span class="map-zone-status">${statusText}</span>
          </div>
        </div>
      `;
    }).join('');

    if (els.mapAiNodes) {
      if (!stageMapNodes || stageMapNodes.length === 0) {
        els.mapAiNodes.innerHTML = '<div class="map-zone-status">Awaiting director node feed...</div>';
      } else {
        els.mapAiNodes.innerHTML = stageMapNodes.map(node => {
          const active = selectedStageNode && selectedStageNode.id === node.id ? ' active' : '';
          const disabled = pendingStageNodeSelection && !mapNodeSelectionInFlight ? '' : ' disabled';
          return `
            <button type="button" class="map-node-btn${active}" data-node-id="${node.id}"${disabled}>
              ${node.name}
              <span class="map-node-meta">${node.type.toUpperCase()} • RISK ${node.risk.toUpperCase()}</span>
            </button>
          `;
        }).join('');
        els.mapAiNodes.querySelectorAll('[data-node-id]').forEach(btn => {
          btn.addEventListener('click', (e) => {
            e.preventDefault();
            handleMapNodeSelect(btn.getAttribute('data-node-id'));
          });
        });
      }
    }

    // Update Heal Select
    const injuredCrew = Object.keys(s.crew).filter(role => s.crew[role].status === 'injured');
    els.mapHealSelect.innerHTML = '<option value="">Select Crew to Heal</option>' + 
      injuredCrew.map(r => `<option value="${r}">${s.crew[r].name} (${r.toUpperCase()})</option>`).join('');
    
    // Update Zone Select
    const compZones = Object.keys(compromised);
    els.mapZoneSelect.innerHTML = '<option value="">Select Compromised Zone</option>' +
      compZones.map(z => `<option value="${z}">${z}</option>`).join('');

    // Update Buttons
    const routeLock = pendingStageNodeSelection || mapNodeSelectionInFlight;
    els.mapTaskHeal.disabled = routeLock || s.medPacks <= 0 || injuredCrew.length === 0;
    els.mapTaskHull.disabled = routeLock || s.repairKits <= 0 || s.hull >= 100;
    els.mapTaskZone.disabled = routeLock || s.repairKits <= 0 || compZones.length === 0;
  }

  function handleMapHeal() {
    const s = GameState.get();
    const role = els.mapHealSelect.value;
    if (!role || s.medPacks <= 0) return;
    
    GameState.healCrew(role);
    s.medPacks--;
    GameState.addLogEntry(`Manual override: Med Pack used to heal ${s.crew[role].name}.`, 'success');
    pushConsequenceChip(`Healed ${s.crew[role].name} -1 Med`, 'good');
    playActionSound();
    triggerScreenFlicker();
    
    renderMapOverlay();
    updateAllPanels();
  }

  function handleMapHull() {
    const s = GameState.get();
    if (s.repairKits <= 0 || s.hull >= 100) return;
    
    GameState.modifyHull(15);
    s.repairKits--;
    GameState.addLogEntry('Manual override: Repair Kit used to reinforce hull. +15%', 'success');
    pushConsequenceChip('Hull Repaired -1 Kit', 'good');
    playActionSound();
    triggerScreenFlicker();
    
    renderMapOverlay();
    updateAllPanels();
  }

  function handleMapZoneRestore() {
    const s = GameState.get();
    const zone = els.mapZoneSelect.value;
    if (!zone || s.repairKits <= 0) return;
    
    GameState.clearCompromisedZone(zone);
    s.repairKits--;
    GameState.addLogEntry(`Manual override: Repair Kit used to restore ${zone}.`, 'success');
    pushConsequenceChip(`${zone} Restored -1 Kit`, 'good');
    playActionSound();
    triggerScreenFlicker();
    
    renderMapOverlay();
    updateAllPanels();
  }

  // ---- Expose ----

  return { init };
})();

// Boot
document.addEventListener('DOMContentLoaded', () => {
  UI.init();
});

export default UI;

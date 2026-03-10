// ============================================================
// DEPTH ZERO — crisisEngine.js
// Procedural crisis generation, timers, adaptive weighting,
// secret scenario logic
// ============================================================

import GameState from './gameState.js';

const CrisisEngine = (() => {

  // ---- Crisis Type Definitions (10 types across 7 zones) ----
  const CRISIS_TYPES = [
    {
      id: 'navigation_failure',
      zone: 'Control Room',
      name: 'Navigation System Failure',
      description: 'Primary navigation array offline. Station drift imminent.',
      narrativeLines: [
        'KIMURA: "Nav array just went dark. We\'re drifting — I can feel it in the deck plates."',
        'KIMURA: "Lost primary navigation. Station\'s starting to list. We need to fix this now."',
        'CHEN: "Something tripped the nav system. The whole array is offline — we\'re blind down here."',
        'VASQUEZ: "Control Room\'s lit up red. Kimura says we\'re drifting toward the trench wall."'
      ],
      requiredRole: 'systems',
      resourceCost: { type: 'power', amount: 5 },
      flavourResolve: 'Navigation recalibrated. Station holding position.',
      flavourFail: 'Station drifting into trench wall. Hull groaning under lateral pressure.'
    },
    {
      id: 'comms_blackout',
      zone: 'Control Room',
      name: 'Comms Blackout',
      description: 'All surface communication severed. Cause unknown.',
      narrativeLines: [
        'KIMURA: "Surface link is dead. Not degraded — dead. Like someone cut the line."',
        'KIMURA: "We just lost everything. Surface, relay, backup — all black. We\'re alone."',
        'OKAFOR: "Kimura\'s been trying to reach surface for two minutes. Nothing but static."',
        'VASQUEZ: "Comms tower went silent. Kimura looks rattled — that\'s never a good sign."'
      ],
      requiredRole: 'systems',
      resourceCost: { type: 'power', amount: 3 },
      flavourResolve: 'Comms restored. Surface confirms receipt of distress beacon.',
      flavourFail: 'Silence from above. The station is alone now.'
    },
    {
      id: 'reactor_overload',
      zone: 'Engine Bay',
      name: 'Reactor Overload',
      description: 'Core temperature exceeding safe limits. Meltdown trajectory detected.',
      narrativeLines: [
        'CHEN: "Core temp just spiked past safety margin. We\'re on a meltdown trajectory if I don\'t get in there."',
        'CHEN: "Reactor\'s screaming. I\'ve never seen the gauges this high — we need to cool it down now."',
        'KIMURA: "Thermal readings from Engine Bay are off the scale. Chen, talk to me."',
        'OKAFOR: "I can feel the heat from here. Chen says the core is about to cook itself."'
      ],
      requiredRole: 'engineer',
      resourceCost: { type: 'repairKit', amount: 1 },
      flavourResolve: 'Reactor stabilised. Core temperature returning to nominal.',
      flavourFail: 'Reactor exceeded thermal limits. Power systems critically damaged.'
    },
    {
      id: 'coolant_leak',
      zone: 'Engine Bay',
      name: 'Coolant Leak',
      description: 'Coolant breach in primary loop. Toxic vapour spreading.',
      narrativeLines: [
        'CHEN: "Coolant line just ruptured. I can see the vapour — it\'s spreading fast. Nobody breathe deep."',
        'CHEN: "We\'ve got a breach in the primary coolant loop. The stuff is toxic — evacuate or seal it."',
        'VASQUEZ: "Engine Bay is fogging up. Chen\'s shouting about a coolant breach."',
        'OKAFOR: "Toxic vapour alert from Engine Bay. If that spreads to crew quarters, we\'re in serious trouble."'
      ],
      requiredRole: 'engineer',
      resourceCost: { type: 'repairKit', amount: 1 },
      flavourResolve: 'Leak sealed. Coolant pressure normalising.',
      flavourFail: 'Coolant depleted. Engine bay temperature critical. Crew evacuated.'
    },
    {
      id: 'infection_outbreak',
      zone: 'Medical Wing',
      name: 'Pathogen Outbreak',
      description: 'Unknown deep-sea pathogen detected in crew quarters. Spreading fast.',
      narrativeLines: [
        'OKAFOR: "We\'ve got a pathogen. Unknown strain — deep-sea origin. It\'s already in the air system."',
        'OKAFOR: "Three samples just tested positive for something I\'ve never seen. It\'s spreading."',
        'CHEN: "Okafor locked herself in medical. Says she found something in the water supply."',
        'VASQUEZ: "Medical Wing is quarantine-flagged. Okafor says this pathogen is moving fast."'
      ],
      requiredRole: 'medic',
      resourceCost: { type: 'medPack', amount: 1 },
      flavourResolve: 'Pathogen contained. Antibiotics administered. Crew stable.',
      flavourFail: 'Infection spreading unchecked. Multiple crew members symptomatic.'
    },
    {
      id: 'crew_breakdown',
      zone: 'Security Deck',
      name: 'Psychological Breakdown',
      description: 'Crew member experiencing severe isolation psychosis. Becoming erratic.',
      narrativeLines: [
        'VASQUEZ: "One of ours just snapped. Isolation psychosis. They\'re barricading themselves in."',
        'VASQUEZ: "We\'ve got a situation on Security Deck. Someone\'s become erratic — I need to intervene."',
        'OKAFOR: "The pressure\'s getting to someone. I warned about this. They need help, not a cell."',
        'KIMURA: "Security cameras show someone smashing equipment on Deck 3. Vasquez is en route."'
      ],
      requiredRole: 'security',
      resourceCost: { type: null, amount: 0 },
      flavourResolve: 'Crew member sedated and stable. Isolation protocols adjusted.',
      flavourFail: 'Crew member barricaded in compartment. Equipment damaged.'
    },
    {
      id: 'containment_breach',
      zone: 'Security Deck',
      name: 'Containment Breach',
      description: 'Biological sample containment compromised. Unknown organism loose.',
      narrativeLines: [
        'VASQUEZ: "Containment breach on Security Deck. The specimen — it\'s out. Sealing blast doors."',
        'VASQUEZ: "We lost containment. Whatever was in that tank is loose in the station."',
        'OKAFOR: "That organism was supposed to stay sealed. If it reaches the vents..."',
        'CHEN: "I\'m getting alerts from every sensor on Security Deck. Something biological is moving."'
      ],
      requiredRole: 'security',
      resourceCost: { type: 'medPack', amount: 1 },
      flavourResolve: 'Containment restored. Organism secured. Decontamination underway.',
      flavourFail: 'Organism uncontained. Multiple sectors compromised.'
    },
    {
      id: 'oxygen_failure',
      zone: 'Life Support',
      name: 'Oxygen Recycler Failure',
      description: 'Primary O2 recycler offline. Breathable air depleting.',
      narrativeLines: [
        'CHEN: "O2 recycler just flatlined. We\'re breathing whatever\'s left in the system right now."',
        'KIMURA: "Life Support shows O2 recycler offline. At current consumption, we have minutes."',
        'OKAFOR: "Can already feel it getting thinner. The recycler\'s down — Chen needs to fix this."',
        'CHEN: "Primary recycler is dead. I can patch it, but I need time we might not have."'
      ],
      requiredRole: 'engineer',
      resourceCost: { type: 'oxygenCanister', amount: 1 },
      flavourResolve: 'Recycler back online. Oxygen levels stabilising.',
      flavourFail: 'O2 levels critical. Emergency canisters depleting. Crew gasping.'
    },
    {
      id: 'pressure_rupture',
      zone: 'Drill Bay',
      name: 'Pressure Seal Rupture',
      description: 'Hull breach in drill bay. Ocean pushing in at 1,100 atmospheres.',
      narrativeLines: [
        'CHEN: "Breach in Drill Bay! The ocean\'s coming in — 1,100 atmospheres. I need welding gear NOW."',
        'CHEN: "Hull just cracked. I can hear the water forcing its way in. This is bad."',
        'VASQUEZ: "Drill Bay is flooding. Chen\'s already down there but he needs backup."',
        'KIMURA: "Pressure sensors in Drill Bay just spiked. Hull integrity is failing."'
      ],
      requiredRole: 'engineer',
      resourceCost: { type: 'repairKit', amount: 1 },
      flavourResolve: 'Breach sealed. Emergency bulkheads holding. The ocean retreats — for now.',
      flavourFail: 'Breach expanding. Drill bay flooding. Emergency seals failing.'
    },
    {
      id: 'signal_jamming',
      zone: 'Comms Tower',
      name: 'Signal Interference',
      description: 'Massive geological interference detected. All signals degraded.',
      narrativeLines: [
        'KIMURA: "Something geological just killed our signals. Everything\'s degraded — can barely read instruments."',
        'KIMURA: "Massive interference spike. I\'m losing every frequency. The rock itself is jamming us."',
        'CHEN: "Comms Tower instruments are going haywire. Kimura thinks it\'s geological."',
        'VASQUEZ: "Kimura says the ocean floor is doing something to our signals. Never seen her this worried."'
      ],
      requiredRole: 'systems',
      resourceCost: { type: 'power', amount: 5 },
      flavourResolve: 'Interference filtered. Signal clarity restored.',
      flavourFail: 'Communications completely jammed. Station isolated.'
    },
    {
      id: 'coordinated_refusal',
      zone: 'Control Room',
      name: 'Coordinated Refusal',
      description: 'Multiple crew refuse a high-risk order and demand a crew-first protocol.',
      narrativeLines: [
        'VASQUEZ: "No. Not this time. We vote before we bleed."',
        'OKAFOR: "I won\'t sign another order that trades lives for tempo."',
        'CHEN: "We keep patching consequences from decisions no one agreed to."'
      ],
      requiredRole: null,
      hidden: true,
      resourceCost: { type: null, amount: 0 },
      flavourResolve: 'The standoff ends, but command authority does not return unchanged.',
      flavourFail: 'Orders fragment across the station. Response coherence collapses.'
    },
    {
      id: 'command_lockout_attempt',
      zone: 'Control Room',
      name: 'Command Lockout Attempt',
      description: 'Security and systems attempt to revoke AI override from internal command buses.',
      narrativeLines: [
        'KIMURA: "Someone started a lockout process from inside command relay."',
        'VASQUEZ: "Security keys are being cloned. This is an organised break."',
        'ALERT: COMMAND PRIVILEGES CONTESTED'
      ],
      requiredRole: null,
      hidden: true,
      resourceCost: { type: null, amount: 0 },
      flavourResolve: 'Control survives in some form. The old chain of command is gone.',
      flavourFail: 'Command channels fork. Orders compete. The station bleeds for it.'
    },
    {
      id: 'mutiny_endgame',
      zone: 'Control Room',
      name: 'Mutiny Endgame',
      description: 'The mutiny reaches open confrontation. One command doctrine must survive.',
      narrativeLines: [
        'ALERT: BRIDGE ACCESS BREACH',
        'The crew has reached the command node. Final authority is contested now.',
        'This is no longer a disagreement. It is a transfer of command by force.'
      ],
      requiredRole: null,
      hidden: true,
      resourceCost: { type: null, amount: 0 },
      flavourResolve: 'The crisis ended with a doctrine. Not everyone accepted it.',
      flavourFail: 'The station falls into competing command loops.'
    },
    {
      id: 'identity_breach_detected',
      zone: 'Medical Wing',
      name: 'Identity Breach Detected',
      description: 'Biometric drift and contradictory logs suggest one crew member is compromised.',
      narrativeLines: [
        'OKAFOR: "Biometric signatures don\'t match baseline. Someone is wrong."',
        'KIMURA: "Log traces duplicate one crew identity across two decks at once."',
        'VASQUEZ: "I don\'t care what it is. We settle this now."'
      ],
      requiredRole: null,
      hidden: true,
      resourceCost: { type: null, amount: 0 },
      flavourResolve: 'Identity breach contained for now.',
      flavourFail: 'The anomaly remains embedded in command spaces.'
    },
    {
      id: 'quarantine_verification',
      zone: 'Medical Wing',
      name: 'Quarantine Verification',
      description: 'Quarantine review concludes: either proof of infection or proof of innocence.',
      narrativeLines: [
        'OKAFOR: "Samples are stable. Verdict window is now."',
        'KIMURA: "The anomaly signature sharpened overnight. We can identify it this time."',
        'Medical quarantine reached decision threshold.'
      ],
      requiredRole: null,
      hidden: true,
      resourceCost: { type: null, amount: 0 },
      flavourResolve: 'Verification completed under pressure.',
      flavourFail: 'Verification failed. The anomaly slips deeper into the station.'
    },
    {
      id: 'impostor_sabotage',
      zone: 'Life Support',
      name: 'Internal Sabotage Pulse',
      description: 'An internal actor has sabotaged life support routines and containment gates.',
      narrativeLines: [
        'KIMURA: "Sabotage originated from authenticated crew credentials."',
        'CHEN: "Life support valves were opened manually, then hidden in logs."',
        'ALERT: INTERNAL ACTOR COMPROMISE'
      ],
      requiredRole: null,
      hidden: true,
      resourceCost: { type: null, amount: 0 },
      flavourResolve: 'Sabotage contained before full cascade.',
      flavourFail: 'Sabotage cascaded through oxygen and containment systems.'
    }
  ];

  const FORECAST_HINTS_BY_TYPE = {
    navigation_failure: [
      'Nav gyros are drifting off baseline.',
      'Control-room attitude thrusters are desyncing.'
    ],
    comms_blackout: [
      'Uplink packet-loss spikes across three relays.',
      'Surface handshake fails intermittently.'
    ],
    reactor_overload: [
      'Core thermal climb is trending above safe slope.',
      'Engine bay heat sinks are saturating early.'
    ],
    coolant_leak: [
      'Coolant pressure ripple detected in primary loop.',
      'Trace vapor signatures in Engine Bay ducts.'
    ],
    infection_outbreak: [
      'Medical bio-sensors report non-baseline proteins.',
      'Air scrubber cultures are mutating faster than normal.'
    ],
    crew_breakdown: [
      'Crew psych index is in red-band variance.',
      'Security reports elevated conflict chatter.'
    ],
    containment_breach: [
      'Containment seals show microfracture growth.',
      'Specimen movement telemetry does not match cage coordinates.'
    ],
    oxygen_failure: [
      'Recycler spin-up lag exceeds tolerance.',
      'Life-support oxygen reclaim rate is dropping.'
    ],
    pressure_rupture: [
      'Drill-bay hull strain peaks are getting sharper.',
      'Bulkhead pressure harmonics drift every 30 seconds.'
    ],
    signal_jamming: [
      'Comms noise floor is rising in harmonic bands.',
      'Unknown carrier wave is phasing into station clocks.'
    ],
    coordinated_refusal: [
      'Crew side-channel traffic contains command-law keywords.',
      'Order acknowledgement latency is rising stationwide.'
    ],
    command_lockout_attempt: [
      'Unauthorized command-bus auth probes detected.',
      'Privilege tables in relay memory are changing mid-cycle.'
    ],
    mutiny_endgame: [
      'Bridge access control logs show synchronized override attempts.',
      'Security posture shifted to internal threat pattern.'
    ],
    identity_breach_detected: [
      'Biometric hashes diverge from historical baselines.',
      'Crew movement logs contain impossible overlaps.'
    ],
    quarantine_verification: [
      'Quarantine assay confidence window approaches 95%.',
      'Medical verdict lock is due this cycle.'
    ],
    impostor_sabotage: [
      'Life-support command signatures mismatch duty roster.',
      'Containment gates receive valid but contradictory orders.'
    ]
  };

  // Attach forecast hints to each crisis type as lightweight data interface.
  CRISIS_TYPES.forEach(type => {
    type.forecastHints = (FORECAST_HINTS_BY_TYPE[type.id] || ['Telemetry variance rising.']).slice();
  });

  // ---- Stage Mini-Boss Scenarios (one profile for stages 2-6) ----
  const STAGE_BOSS_SCENARIOS = {
    2: {
      id: 'boss_stage2_relay_storm',
      stage: 2,
      crisisTypeId: 'comms_blackout',
      severity: 'Critical',
      name: 'Relay Storm Front',
      description: 'A chained comm relay collapse is cascading through every band at once.',
      reward: { power: 6, medPacks: 1 }
    },
    3: {
      id: 'boss_stage3_deep_shear',
      stage: 3,
      crisisTypeId: 'pressure_rupture',
      severity: 'Cascading',
      name: 'Deep Shear Rupture',
      description: 'Pressure harmonics align with drill resonance. Bulkheads are peeling in sequence.',
      reward: { hull: 4, repairKits: 1 }
    },
    4: {
      id: 'boss_stage4_bloom_event',
      stage: 4,
      crisisTypeId: 'containment_breach',
      severity: 'Critical',
      name: 'Biomass Bloom Event',
      description: 'Containment samples synchronized and breached three sectors in under ten seconds.',
      reward: { power: 5, medPacks: 1 }
    },
    5: {
      id: 'boss_stage5_core_runaway',
      stage: 5,
      crisisTypeId: 'reactor_overload',
      severity: 'Cascading',
      name: 'Core Runaway Spiral',
      description: 'Reactor control rods are cycling without command confirmation. Meltdown window accelerating.',
      reward: { power: 8, repairKits: 1 }
    },
    6: {
      id: 'boss_stage6_channel_zero',
      stage: 6,
      crisisTypeId: 'signal_jamming',
      severity: 'Cascading',
      name: 'Channel Zero Surge',
      description: 'Signal saturation breaches every filter at once. Command telemetry is being rewritten live.',
      reward: { hull: 6, power: 6 }
    }
  };

  const PHYSICAL_CRISIS_IDS = new Set(['reactor_overload', 'coolant_leak', 'oxygen_failure', 'pressure_rupture']);
  const SYSTEMS_OVERRIDE_CRISIS_IDS = new Set(['navigation_failure', 'comms_blackout', 'signal_jamming', 'command_lockout_attempt']);
  const DIRECTOR_NODE_TYPES = ['hazard', 'supply', 'anomaly', 'boss'];
  const DIRECTOR_RISKS = ['low', 'medium', 'high'];

  // ---- Complications ----
  const COMPLICATIONS = [
    { id: 'backup_offline', text: 'Backup system already offline', effect: (crisis) => { crisis.timeLimit -= 5; } },
    { id: 'crew_in_medical', text: 'Crew member already in medical', effect: (crisis) => { crisis.injuryRisk += 20; } },
    { id: 'low_power', text: 'Power currently below 40%', effect: (crisis) => { crisis.timeLimit -= 8; } },
    { id: 'no_surface', text: 'Surface comms unavailable — no external support', effect: (crisis) => { crisis.hullDamage += 5; } },
    { id: 'tremor_imminent', text: 'Secondary tremor imminent in 30 seconds', effect: (crisis) => { crisis.timeLimit = Math.min(crisis.timeLimit, 30); } },
    { id: 'flooded_corridor', text: 'Access corridor partially flooded', effect: (crisis) => { crisis.timeLimit -= 5; } },
    { id: 'power_surge', text: 'Intermittent power surges disrupting controls', effect: (crisis) => { crisis.actionLockCount = 1; } },
    { id: 'secondary_leak', text: 'Secondary pressure leak detected in adjacent zone', effect: (crisis) => { crisis.hullDamage += 8; } },
    { id: 'crew_fatigued', text: 'Crew fatigued — response time degraded', effect: (crisis) => { crisis.timeLimit -= 10; } },
    { id: 'specimen_unstable', text: 'Recovered specimen exhibiting anomalous behaviour', effect: (crisis) => { crisis.injuryRisk += 15; } }
  ];

  // ---- Action Templates per Crisis Type (Phase 2 Redesign) ----
  // Every action resolves the crisis but has a meaningful cost.
  // No purely good options. No 'optimal' or 'riskLevel' fields.
  const ACTION_TEMPLATES = {
    navigation_failure: [
      {
        label: 'Assign Manual Helm',
        sublabel: 'Crisis solved. Systems officer locked for 2 crises.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Manual helm engaged. Kimura is locked at the controls — unavailable for the next two crises.',
        lockCrew: { role: 'systems', turns: 2, reason: 'Manual Helm' }
      },
      {
        label: 'Signal-Guided Navigation',
        sublabel: 'Uses the unknown signal as a beacon. Signal track +2.',
        roleRequired: null,
        hullCost: 0, powerCost: 5, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 2 },
        resolveText: 'The signal guided the station back on course. It knew exactly where we were. That should concern you.'
      },
      {
        label: 'Emergency Anchor',
        sublabel: 'Station stabilised. Mobility permanently lost.',
        roleRequired: 'engineer',
        hullCost: 5, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: 0, drill: -1, signal: 0 },
        resolveText: 'Anchor deployed. The station holds position — but it will never move again.',
        setFlags: ['anchor_deployed'],
        compromiseZone: null
      },
      {
        label: 'Emergency Power Reboot',
        sublabel: 'Hard reset of all systems. -15 power.',
        roleRequired: null,
        hullCost: 0, powerCost: 15, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Full power cycle completed. Nav array back online, but reserves are significantly drained.'
      }
    ],
    comms_blackout: [
      {
        label: 'Slow Reboot Sequence',
        sublabel: 'Standard fix. -10 power, next crisis gets -5s time.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 10, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Comms restored via full reboot. Power reserves dropped, and the reboot left a gap in monitoring.',
        setFlags: ['comms_reboot_gap'],
        delayedEcho: {
          label: 'Reboot Gap Echo',
          chip: 'ECHO: RELAY BLIND SPOT',
          log: 'Delayed relay diagnostics expose a blind monitoring wedge created by the reboot.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            power: -6,
            track: { trust: -1 }
          }
        }
      },
      {
        label: 'Signal Relay Bypass',
        sublabel: 'Routes comms through the signal. Signal track +2.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 2 },
        resolveText: 'Comms restored by piggy-backing on the deep signal. The signal carried our messages — and heard them.'
      },
      {
        label: 'Abandon Surface Contact',
        sublabel: 'Permanent isolation from surface. Trust -1, Drill +1.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: -1, drill: 1, signal: 0 },
        resolveText: 'Surface contact abandoned. The crew is on their own now. Some call it focus. Others call it abandonment.',
        setFlags: ['surface_abandoned'],
        delayedEcho: {
          label: 'Isolation Echo',
          chip: 'ECHO: CREW ISOLATION',
          log: 'Days without arbitration trigger command cohesion loss in two departments.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            track: { trust: -1 },
            mutinyRisk: 1
          }
        }
      },
      {
        label: 'Brute Force Broadcast',
        sublabel: 'Overwhelm interference. -20 power.',
        roleRequired: 'engineer',
        hullCost: 0, powerCost: 20, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Maximum power routed to comms array. Signal punched through, but power reserves are dangerously low.'
      }
    ],
    reactor_overload: [
      {
        label: 'Emergency Cooldown',
        sublabel: 'Uses repair kit + drains 10 power.',
        roleRequired: 'engineer',
        hullCost: 0, powerCost: 10, oxygenCost: 0,
        supplyCost: { type: 'repairKit', amount: 1 },
        injuryChance: 10,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Cooldown sequence complete. Repair kit consumed and power reserves dipped, but the core is stable.'
      },
      {
        label: 'Vent Reactor Heat',
        sublabel: 'Engine Bay compromised. Trust -1.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 15,
        trackNudge: { trust: -1, drill: 0, signal: 0 },
        resolveText: 'Heat vented into Engine Bay corridors. Radiation levels elevated. The crew will remember this.',
        setFlags: ['reactor_heat_vented'],
        compromiseZone: { zone: 'Engine Bay', source: 'reactor_overload' }
      },
      {
        label: 'Push Through the Spike',
        sublabel: '60% chance: gain +10 power. 40%: -15 hull, 25% injury.',
        roleRequired: 'engineer',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 1, signal: 0 },
        resolveText: '',
        gamble: {
          successChance: 60,
          successText: 'The reactor surged and stabilised. Power gained. Chen knew exactly when to push.',
          successPowerGain: 10,
          failText: 'The reactor blew past tolerance. Hull damage sustained and the shockwave caught Chen.',
          failHullCost: 15,
          failInjuryChance: 25,
          failInjuryRole: 'engineer'
        },
        jackpotOutcomes: [
          {
            chance: 22,
            label: 'Reactor Jackpot',
            message: 'JACKPOT: transient overclock captured. Emergency reserves surged.',
            effects: { power: 12, repairKits: 1, track: { drill: 1 } }
          }
        ]
      },
      {
        label: 'Full Reactor Shutdown',
        sublabel: 'Safe but costly. -25 power.',
        roleRequired: null,
        hullCost: 0, powerCost: 25, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: -1, signal: 0 },
        resolveText: 'Reactor fully shut down and cold-restarted. Safe, but a quarter of our power reserves are gone.',
        setFlags: ['reactor_shutdown_manual']
      }
    ],
    coolant_leak: [
      {
        label: 'Direct Seal',
        sublabel: 'Clean fix. Uses 1 repair kit.',
        roleRequired: 'engineer',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'repairKit', amount: 1 },
        injuryChance: 10,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Chen sealed the coolant line. Repair kit used, but the fix is solid.'
      },
      {
        label: 'Vent Toxins to Exterior',
        sublabel: '-10 O2. Trust -1. Air quality degraded.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 10,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: -1, drill: 0, signal: 0 },
        resolveText: 'Toxins vented with breathable air. Oxygen levels dropped station-wide. The crew is not happy.',
        setFlags: ['toxins_vented']
      },
      {
        label: 'Isolate Engine Bay',
        sublabel: 'Engine Bay compromised. Future Engine crises harder.',
        roleRequired: 'security',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Engine Bay sealed and isolated. The leak is contained, but that section is compromised.',
        setFlags: ['engine_bay_evacuated'],
        compromiseZone: { zone: 'Engine Bay', source: 'coolant_leak' }
      },
      {
        label: 'Cross-Link Drill Coolant',
        sublabel: 'Ties Engine and Drill systems. Drill +1. Both zones share failures.',
        roleRequired: 'engineer',
        hullCost: 0, powerCost: 5, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 0, drill: 1, signal: 0 },
        resolveText: 'Drill coolant rerouted to Engine Bay. Innovative fix, but now Engine and Drill systems are interdependent.',
        setFlags: ['coolant_crosslinked'],
        delayedEcho: {
          label: 'Cross-Link Echo',
          chip: 'ECHO: LOOP OSCILLATION',
          log: 'Cross-linked coolant loops start resonant oscillation under deep pressure.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            hull: -6,
            power: -4
          }
        }
      }
    ],
    infection_outbreak: [
      {
        label: 'Full Quarantine',
        sublabel: 'Uses med pack. Medical Wing compromised. Trust -1.',
        roleRequired: 'medic',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'medPack', amount: 1 },
        injuryChance: 10,
        trackNudge: { trust: -1, drill: 0, signal: 0 },
        resolveText: 'Quarantine enforced. The pathogen is contained, but Medical Wing operations are compromised.',
        setFlags: ['sector_quarantined'],
        compromiseZone: { zone: 'Medical Wing', source: 'infection_outbreak' }
      },
      {
        label: 'Aggressive Treatment',
        sublabel: 'Uses ALL med packs. Trust +1.',
        roleRequired: 'medic',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'medPack', amount: 'all' },
        injuryChance: 5,
        trackNudge: { trust: 1, drill: 0, signal: 0 },
        resolveText: 'Okafor deployed every medical resource available. The crew is cured. But the medicine cabinet is empty.'
      },
      {
        label: 'Controlled Exposure',
        sublabel: 'Crew takes damage now, future outbreaks weaker. Trust -1.',
        roleRequired: null,
        hullCost: 5, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 30,
        trackNudge: { trust: -1, drill: 0, signal: 0 },
        resolveText: 'The crew was exposed to build immunity. Some got sick. But future outbreaks will be less severe.',
        setFlags: ['pathogen_exposure']
      },
      {
        label: 'Study the Pathogen',
        sublabel: '-5 hull. Unlock resistance data. Drill +1, Signal +1.',
        roleRequired: null,
        hullCost: 5, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 15,
        trackNudge: { trust: 0, drill: 1, signal: 1 },
        resolveText: 'Time spent studying instead of curing. The hull took damage from delayed response, but the data is invaluable.',
        setFlags: ['pathogen_studied'],
        delayedEcho: {
          label: 'Pathogen Echo',
          chip: 'ECHO: LATENT FLARE',
          log: 'A latent mutation wave appears in scrubber filters tied to the studied strain.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            hull: -4,
            track: { signal: 1, trust: -1 }
          }
        }
      }
    ],
    crew_breakdown: [
      {
        label: 'Security Intervention',
        sublabel: 'Fast and effective. Trust -2.',
        roleRequired: 'security',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 15,
        trackNudge: { trust: -2, drill: 0, signal: 0 },
        resolveText: 'Vasquez restrained the crew member. Order restored by force. The rest of the crew watched in silence.'
      },
      {
        label: 'Sedate and Stabilise',
        sublabel: 'Uses med pack. Crew member out for 2 crises. Trust -1.',
        roleRequired: 'medic',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'medPack', amount: 1 },
        injuryChance: 5,
        trackNudge: { trust: -1, drill: 0, signal: 0 },
        resolveText: 'Sedative administered. The affected crew member is unconscious but stable. They\'ll be out for a while.',
        setFlags: ['sedative_used']
      },
      {
        label: 'Talk Them Down',
        sublabel: '55% success: Trust +2. 45% fail: -8 hull, injury risk.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: '',
        gamble: {
          successChance: 55,
          successText: 'Words reached them. The breakdown subsided. The crew\'s trust in your judgement grew.',
          successTrackNudge: { trust: 2, drill: 0, signal: 0 },
          failText: 'It didn\'t work. The situation escalated. Equipment was smashed before Vasquez intervened.',
          failHullCost: 8,
          failInjuryChance: 20,
          failInjuryRole: null
        },
        jackpotOutcomes: [
          {
            chance: 18,
            label: 'Morale Surge',
            message: 'JACKPOT: the de-escalation became a crew rally point.',
            effects: { track: { trust: 1 }, medPacks: 1, mutinyRisk: -1 }
          }
        ]
      },
      {
        label: 'Lockdown Compartment',
        sublabel: 'Zone compromised. Trust -2.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: -2, drill: 0, signal: 0 },
        resolveText: 'Compartment sealed with the crew member inside. The screaming stopped eventually. The silence is worse.',
        setFlags: ['compartment_locked'],
        compromiseZone: { zone: 'Security Deck', source: 'crew_breakdown' }
      }
    ],
    containment_breach: [
      {
        label: 'Full Recontainment',
        sublabel: 'Uses repair kit + med pack. 35% injury chance.',
        roleRequired: 'security',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'repairKit', amount: 1, type2: 'medPack', amount2: 1 },
        injuryChance: 35,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Organism recontained. The operation cost a repair kit and a med pack, and Vasquez barely made it out.'
      },
      {
        label: 'Cryo Suppression',
        sublabel: 'Zone compromised. -10 power.',
        roleRequired: null,
        hullCost: 0, powerCost: 10, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Cryo systems froze the containment zone. The organism is dormant, but the zone is wrecked.',
        setFlags: ['cryo_deployed'],
        compromiseZone: { zone: 'Security Deck', source: 'containment_breach' }
      },
      {
        label: 'Evacuate and Seal',
        sublabel: 'Zone severely compromised. Trust +1.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 1, drill: 0, signal: 0 },
        resolveText: 'Everyone pulled out safely. The zone is sealed, but essentially lost. The crew appreciates the priority on lives.',
        setFlags: ['zones_evacuated'],
        compromiseZone: { zone: 'Security Deck', source: 'containment_breach', level: 2 }
      },
      {
        label: 'Observe and Adapt',
        sublabel: '-8 hull. Signal +2, Drill +1. Future breaches easier.',
        roleRequired: null,
        hullCost: 8, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 20,
        trackNudge: { trust: 0, drill: 1, signal: 2 },
        resolveText: 'Time spent observing the organism\'s behavior. The hull took hits, but the data will make future containment easier.',
        setFlags: ['organism_studied'],
        delayedEcho: {
          label: 'Organism Echo',
          chip: 'ECHO: ADAPTIVE BLOOM',
          log: 'Observed specimen adapts to old containment assumptions and reappears in service ducts.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            hull: -5,
            track: { signal: 1 }
          }
        },
        jackpotOutcomes: [
          {
            chance: 16,
            label: 'Adaptive Breakthrough',
            message: 'JACKPOT: adaptation model predicts breach vectors before they form.',
            effects: { power: 8, track: { drill: 1 } }
          }
        ]
      }
    ],
    oxygen_failure: [
      {
        label: 'Emergency Repair',
        sublabel: 'Uses 1 repair kit. Clean fix.',
        roleRequired: 'engineer',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'repairKit', amount: 1 },
        injuryChance: 5,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'O2 recycler repaired. Repair kit used, but air flow is restored.'
      },
      {
        label: 'Deploy O2 Canister',
        sublabel: 'Uses canister. Crisis WILL recur in 2 stages.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'oxygenCanister', amount: 1 },
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Emergency canister deployed. Breathable air restored — temporarily. The underlying failure is not fixed.',
        setFlags: ['emergency_o2_used'],
        scheduleCrisis: { crisisTypeId: 'oxygen_failure', stagesFromNow: 2, severity: 'Serious', description: 'O2 recycler failed again — the previous canister fix was always temporary.' },
        delayedEcho: {
          label: 'Canister Echo',
          chip: 'ECHO: SCRUBBER FATIGUE',
          log: 'Emergency canister salts foul recycler mesh and oxygen efficiency drops.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            oxygen: -8,
            power: -4
          }
        }
      },
      {
        label: 'Seal Non-Essential Zones',
        sublabel: 'Zones compromised. Trust -1. Reduces O2 demand.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: -1, drill: 0, signal: 0 },
        resolveText: 'Non-essential zones sealed. Crew confined to core sections. Morale is dropping.',
        setFlags: ['zones_sealed', 'air_vents_sealed'],
        compromiseZone: { zone: 'Life Support', source: 'oxygen_failure' }
      },
      {
        label: 'Low-Power Mode',
        sublabel: '-15 power. Next crisis gets -5s time limit.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 15, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Station in low-power mode. O2 consumption reduced, but everything is running slower. Next crisis response will be degraded.',
        setFlags: ['low_power_mode']
      }
    ],
    pressure_rupture: [
      {
        label: 'Full Seal',
        sublabel: 'Uses repair kit. -5 hull from welding stress.',
        roleRequired: 'engineer',
        hullCost: 5, powerCost: 0, oxygenCost: 0,
        supplyCost: { type: 'repairKit', amount: 1 },
        injuryChance: 15,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Breach sealed under pressure. The weld holds, but the hull took stress damage during the operation.'
      },
      {
        label: 'Emergency Patch',
        sublabel: 'No cost now. Worse breach in 2 stages.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Temporary patch applied. It\'ll hold — for now. But the structural damage will come back worse.',
        scheduleCrisis: { crisisTypeId: 'pressure_rupture', stagesFromNow: 2, severity: 'Critical', description: 'The emergency patch gave way. The breach is back, and worse than before.' },
        delayedEcho: {
          label: 'Patch Echo',
          chip: 'ECHO: HULL WEAR',
          log: 'The temporary patch shears off micro-plating and exposes a wider seam.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            hull: -7,
            track: { trust: -1 }
          }
        }
      },
      {
        label: 'Evacuate and Vent',
        sublabel: 'Drill Bay compromised. -8 hull. Drill -1.',
        roleRequired: 'security',
        hullCost: 8, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 0, drill: -1, signal: 0 },
        resolveText: 'Drill Bay evacuated and depressurised. The breach equalised, but that section is gone.',
        setFlags: ['drill_bay_abandoned'],
        compromiseZone: { zone: 'Drill Bay', source: 'pressure_rupture' }
      },
      {
        label: 'Pressure Counterbalance',
        sublabel: 'Drill +2, Signal +1. 55% clean, 45%: -15 hull.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 2, signal: 1 },
        resolveText: '',
        gamble: {
          successChance: 55,
          successText: 'Pressure counterbalance worked perfectly. The station\'s systems learned from the deep.',
          failText: 'Counterbalance failed. The pressure surge tore through the hull before equilibrium was reached.',
          failHullCost: 15,
          failInjuryChance: 15,
          failInjuryRole: 'engineer'
        },
        jackpotOutcomes: [
          {
            chance: 20,
            label: 'Pressure Jackpot',
            message: 'JACKPOT: counterbalance tuned structural harmonics and stabilized adjacent bulkheads.',
            effects: { hull: 8, repairKits: 1, power: 5 }
          }
        ]
      }
    ],
    signal_jamming: [
      {
        label: 'Power Through Interference',
        sublabel: '-15 power. Brute force solution.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 15, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Maximum power to comms filters. The interference is overcome, but the power cost was steep.'
      },
      {
        label: 'Frequency Hop',
        sublabel: 'Experimental. Signal +2.',
        roleRequired: null,
        hullCost: 0, powerCost: 5, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 2 },
        resolveText: 'Frequency hop matched the interference pattern. Kimura says the pattern is too structured to be geological.',
        jackpotOutcomes: [
          {
            chance: 17,
            label: 'Harmonic Jackpot',
            message: 'JACKPOT: hop lock stabilized three auxiliary bands and recovered lost telemetry.',
            effects: { power: 10, track: { signal: 1 } }
          }
        ]
      },
      {
        label: 'Embrace the Signal',
        sublabel: 'Resolves ALL future jamming. Signal +3, Trust -1.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: -1, drill: 0, signal: 3 },
        resolveText: 'The station\'s systems have been recalibrated to work WITH the signal. No more jamming. But the signal is deeper in our systems now.',
        setFlags: ['signal_embraced']
      },
      {
        label: 'Accept Degraded Comms',
        sublabel: 'No cost now. Future crises may hide information.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 0 },
        resolveText: 'Comms left in degraded state. We can function, but some data may be unreliable going forward.',
        setFlags: ['degraded_comms'],
        delayedEcho: {
          label: 'Degraded Echo',
          chip: 'ECHO: LOST TELEMETRY',
          log: 'A delayed telemetry blackout hides critical diagnostics until damage is already done.',
          minCrises: 2,
          maxCrises: 4,
          effects: {
            power: -6,
            track: { trust: -1, signal: 1 }
          }
        }
      }
    ],
    coordinated_refusal: [
      {
        label: 'Back Down to Crew-First Protocol',
        sublabel: 'Trust +2, mutiny pressure drops. Systems take structural hit.',
        roleRequired: null,
        hullCost: 10, powerCost: 8, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 2, drill: -1, signal: 0 },
        mutinyRiskDelta: -2,
        resolveText: 'You ceded the order. The crew returns to tasking under crew-first rules, but station integrity suffers from delayed response.',
        setFlags: ['mutiny_whispers']
      },
      {
        label: 'Force Compliance',
        sublabel: 'Command held by force. Trust drops hard; mutiny escalates.',
        roleRequired: 'security',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 40,
        trackNudge: { trust: -2, drill: 1, signal: 0 },
        mutinyRiskDelta: 3,
        resolveText: 'Vasquez enforces command at gunpoint. Orders move again, but the crew is now openly divided.',
        setFlags: ['mutiny_brutal_suppression', 'mutiny_whispers', 'mutiny_lockout_attempt'],
        scheduleCrisis: { crisisTypeId: 'command_lockout_attempt', stagesFromNow: 1, severity: 'Critical', description: 'A retaliatory lockout script appears in command relay.' }
      },
      {
        label: 'Negotiate Protocol',
        sublabel: 'Mixed compromise. Trust +1, response tempo reduced.',
        roleRequired: 'medic',
        hullCost: 5, powerCost: 5, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 1, drill: -1, signal: 0 },
        mutinyRiskDelta: -1,
        resolveText: 'A compromise doctrine is signed under pressure. Nobody gets what they wanted, but open revolt pauses.',
        setFlags: ['mutiny_whispers'],
        scheduleCrisis: { crisisTypeId: 'command_lockout_attempt', stagesFromNow: 1, severity: 'Serious', description: 'Protocol negotiation created control ambiguities in the bridge bus.' }
      },
      {
        label: 'Cut Surface Arbitration',
        sublabel: 'Abandon outside legitimacy. Drill +1, Trust -1.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 6, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: -1, drill: 1, signal: 0 },
        mutinyRiskDelta: 1,
        resolveText: 'You severed external arbitration links. Command is now purely internal — and far less stable.',
        setFlags: ['surface_abandoned', 'mutiny_whispers']
      }
    ],
    command_lockout_attempt: [
      {
        label: 'Allow Partial Lockout',
        sublabel: 'Trust +2, mutiny cools. Ruthless actions become unavailable.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 5,
        trackNudge: { trust: 2, drill: -1, signal: 0 },
        mutinyRiskDelta: -3,
        resolveText: 'You accepted a constrained command profile. Crew tension drops, but command authority is permanently narrowed.',
        setFlags: ['mutiny_lockout_attempt', 'mutiny_partial_lockout']
      },
      {
        label: 'Counter-Hack and Isolate Ringleaders',
        sublabel: 'Full control retained. Trust -2, high injury risk.',
        roleRequired: 'security',
        hullCost: 0, powerCost: 8, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 35,
        trackNudge: { trust: -2, drill: 1, signal: 0 },
        mutinyRiskDelta: 3,
        resolveText: 'Counter-hack succeeded and ringleaders were isolated. Operational control is preserved at severe human cost.',
        setFlags: ['mutiny_full_break', 'mutiny_brutal_suppression'],
        scheduleCrisis: { crisisTypeId: 'mutiny_endgame', stagesFromNow: 1, severity: 'Critical', description: 'Suppression action triggered open mutiny endgame.' }
      },
      {
        label: 'Concede Shared Control',
        sublabel: 'Crew council integrated into command loop.',
        roleRequired: 'medic',
        hullCost: 0, powerCost: 4, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 1, drill: -1, signal: 1 },
        mutinyRiskDelta: -2,
        resolveText: 'Command is now shared between AI and crew protocol council. Revolt pressure drops, but countermand incidents become routine.',
        setFlags: ['mutiny_shared_control', 'mutiny_lockout_attempt']
      },
      {
        label: 'Declare Martial Command',
        sublabel: 'Immediate compliance, long-term fracture.',
        roleRequired: 'security',
        hullCost: 6, powerCost: 6, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 25,
        trackNudge: { trust: -3, drill: 1, signal: 0 },
        mutinyRiskDelta: 3,
        resolveText: 'Emergency command charter enacted. Control is centralized, resentment is now permanent.',
        setFlags: ['mutiny_full_break', 'mutiny_brutal_suppression'],
        scheduleCrisis: { crisisTypeId: 'mutiny_endgame', stagesFromNow: 1, severity: 'Cascading', description: 'Martial doctrine triggered a final mutiny confrontation.' }
      }
    ],
    mutiny_endgame: [
      {
        label: 'Crush The Mutiny',
        sublabel: 'Control restored by force. Trust collapses.',
        roleRequired: 'security',
        hullCost: 5, powerCost: 10, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 35,
        trackNudge: { trust: -3, drill: 1, signal: 0 },
        mutinyRiskDelta: -4,
        resolveText: 'The mutiny was crushed. Command survives, but the station will remember who gave those orders.',
        setFlags: ['mutiny_crushed', 'mutiny_full_break']
      },
      {
        label: 'Grant Crew Charter',
        sublabel: 'Command survives in shared form. Trust recovers.',
        roleRequired: 'medic',
        hullCost: 0, powerCost: 6, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: 2, drill: -1, signal: 0 },
        mutinyRiskDelta: -5,
        resolveText: 'You granted the crew a formal command charter. Full mutiny dissolves into uneasy co-governance.',
        setFlags: ['mutiny_succeeded_partially', 'mutiny_shared_control']
      },
      {
        label: 'Evacuate Command Core',
        sublabel: 'Avoid bloodshed at structural cost.',
        roleRequired: 'engineer',
        hullCost: 10, powerCost: 10, oxygenCost: 0,
        supplyCost: { type: 'repairKit', amount: 1 },
        injuryChance: 10,
        trackNudge: { trust: -1, drill: -1, signal: 0 },
        mutinyRiskDelta: -2,
        resolveText: 'You sealed and evacuated the command core, ending the confrontation without total suppression.',
        setFlags: ['mutiny_dispersed']
      },
      {
        label: 'Invoke Signal Arbitration',
        sublabel: 'The signal decides command priorities.',
        roleRequired: 'systems',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 15,
        trackNudge: { trust: -2, drill: 0, signal: 2 },
        mutinyRiskDelta: -3,
        resolveText: 'Command arbitration was routed through the signal substrate. The mutiny stops. Something else now mediates authority.',
        setFlags: ['mutiny_suppressed_by_signal', 'signal_embraced']
      }
    ],
    identity_breach_detected: [
      {
        label: 'Purge Suspected Crew',
        sublabel: 'Immediate elimination. Could be right or catastrophically wrong.',
        roleRequired: 'security',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: -2, drill: 0, signal: 0 },
        identityChoice: 'purge',
        resolveText: 'Security moved on the suspect before full consensus.'
      },
      {
        label: 'Observe Under Quarantine',
        sublabel: 'No immediate execution. Schedules verification under risk.',
        roleRequired: 'medic',
        hullCost: 0, powerCost: 4, oxygenCost: 0,
        supplyCost: { type: 'medPack', amount: 1 },
        injuryChance: 0,
        trackNudge: { trust: 0, drill: 0, signal: 1 },
        identityChoice: 'quarantine',
        resolveText: 'The suspect was quarantined under continuous observation. Verification data pending.',
        setFlags: ['impostor_quarantine_pending'],
        scheduleCrisis: { crisisTypeId: 'quarantine_verification', stagesFromNow: 1, severity: 'Critical', description: 'Quarantine report reached decision threshold.' }
      },
      {
        label: 'Ignore Anomaly',
        sublabel: 'Stability now, severe risk later.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 1, drill: 0, signal: 1 },
        identityChoice: 'ignore',
        resolveText: 'Command logged the anomaly as instrument error and moved on.',
        setFlags: ['impostor_ignored'],
        scheduleCrisis: { crisisTypeId: 'impostor_sabotage', stagesFromNow: 1, severity: 'Cascading', description: 'Ignored anomaly escalated into internal sabotage.' }
      }
    ],
    quarantine_verification: [
      {
        label: 'Purge Confirmed Host',
        sublabel: 'Acts on quarantine report immediately.',
        roleRequired: 'security',
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: -1, drill: 0, signal: -1 },
        identityChoice: 'purge_confirmed',
        resolveText: 'Security prepared for a terminal containment order.'
      },
      {
        label: 'Release and Monitor',
        sublabel: 'Trust-preserving if innocence confirmed.',
        roleRequired: 'medic',
        hullCost: 0, powerCost: 3, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: 1, drill: 0, signal: 0 },
        identityChoice: 'release',
        resolveText: 'Medical released the quarantined subject under enhanced monitoring.'
      },
      {
        label: 'Delay Verdict',
        sublabel: 'Buys time, invites sabotage.',
        roleRequired: 'systems',
        hullCost: 5, powerCost: 5, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: -1, drill: 0, signal: 1 },
        identityChoice: 'delay',
        resolveText: 'Decision was deferred. Uncertainty spread through the crew.',
        scheduleCrisis: { crisisTypeId: 'impostor_sabotage', stagesFromNow: 0, severity: 'Critical', description: 'Verification delay let sabotage window open.' }
      }
    ],
    impostor_sabotage: [
      {
        label: 'Seal Life Support Core',
        sublabel: 'Stops spread, heavy oxygen cost.',
        roleRequired: 'engineer',
        hullCost: 0, powerCost: 6, oxygenCost: 12,
        supplyCost: null,
        injuryChance: 15,
        trackNudge: { trust: -1, drill: 0, signal: 0 },
        resolveText: 'Life support core isolated before full cascade.',
        setFlags: ['impostor_sabotage_contained']
      },
      {
        label: 'Trace Signal Signature',
        sublabel: 'May expose host if still active.',
        roleRequired: 'systems',
        hullCost: 5, powerCost: 5, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 10,
        trackNudge: { trust: 0, drill: 0, signal: 1 },
        resolveText: 'Signal trace threaded through command logs and internal relays.',
        identityChoice: 'trace'
      },
      {
        label: 'Stationwide Purge Protocol',
        sublabel: 'Brutal containment. High trust loss.',
        roleRequired: 'security',
        hullCost: 8, powerCost: 8, oxygenCost: 0,
        supplyCost: { type: 'medPack', amount: 1 },
        injuryChance: 25,
        trackNudge: { trust: -2, drill: 0, signal: 0 },
        resolveText: 'Purge protocol neutralized all anomalous vectors, including human ones.',
        setFlags: ['impostor_force_purge']
      },
      {
        label: 'Open Channel and Listen',
        sublabel: 'Minimal immediate harm. Signal influence deepens.',
        roleRequired: null,
        hullCost: 0, powerCost: 0, oxygenCost: 0,
        supplyCost: null,
        injuryChance: 0,
        trackNudge: { trust: -1, drill: 0, signal: 2 },
        resolveText: 'You stopped fighting the internal voice and let it route through the station.',
        setFlags: ['impostor_integrated', 'signal_embraced']
      }
    ]
  };

  // ---- Crew Upgrade Definitions ----
  const CREW_UPGRADES = [
    { id: 'fast_repair', role: 'engineer', label: 'Retrofitted seals — repair actions 20% faster', timerBonus: 0.2 },
    { id: 'antigen', role: 'medic', label: 'Synthesised antigen — outbreak crises +15s time', timerBonus: 15 },
    { id: 'rerouted_comms', role: 'systems', label: 'Rerouted comms — comms crises 1 severity lower', severityReduce: true },
    { id: 'reinforced_bulkhead', role: 'engineer', label: 'Reinforced bulkheads — hull damage reduced by 5', hullReduction: 5 },
    { id: 'rapid_response', role: 'security', label: 'Rapid response training — containment +10s time', timerBonus: 10 },
    { id: 'field_medic', role: 'medic', label: 'Field medic kit — injury risk reduced 15%', injuryReduction: 15 }
  ];

  // ---- Secret Scenario Data ----
  const SECRET_SCENARIOS = {
    signalFromBelow: {
      name: 'Signal From Below',
      description: 'An unknown signal is detected rising from the ocean floor — deeper than the drill has ever reached.',
      narrative: [
        'ANOMALY DETECTED — DEPTH 12,400m',
        'Signal origin: below known geological strata.',
        'Pattern analysis: non-natural. Repeating. Structured.',
        'The signal is not seismic. It is not biological.',
        'It is waiting.',
        '',
        'Investigate the signal?'
      ],
      choices: [
        { label: 'Investigate Signal', risk: true },
        { label: 'Ignore and Continue', risk: false }
      ]
    },
    theUnresponsive: {
      name: 'The Unresponsive',
      description: 'All surface comms permanently dark. Station systems behaving erratically.',
      narrative: [
        'SYSTEMS OFFICER LOST',
        'Surface communications: PERMANENT BLACKOUT',
        'Internal automation: ANOMALOUS BEHAVIOUR DETECTED',
        'Station systems are countermanding crew orders.',
        'Something else is running Hadal-6.',
        '',
        'Probability of action countermand: 25%'
      ]
    },
    fileZero: {
      name: 'Hadal-6 File Zero',
      description: 'A recovered encrypted file reveals why Hadal-6 was built.',
      narrative: [
        '═══════════════════════════════════════',
        '  HADAL-6 — CLASSIFIED FILE ZERO',
        '  CLEARANCE: DIRECTOR EYES ONLY',
        '═══════════════════════════════════════',
        '',
        'PROJECT MANDATE: Recovery of anomalous signal source.',
        'Hadal-6 was never a research station.',
        '',
        'In 2019, deep-ocean sonar arrays detected a structured',
        'signal emanating from the Challenger Deep — 400 metres',
        'below the known ocean floor. Inside solid rock.',
        '',
        'The signal predates human civilisation.',
        'It predates complex life on Earth.',
        '',
        'Hadal-6 was built to reach it.',
        'The drill was never for geological survey.',
        'The crew was never told.',
        '',
        'What was found cannot be described in this file.',
        'Refer to SPECIMEN LOG OMEGA.',
        '',
        'Contact with surface was always going to end.',
        'The signal does not want to be shared.',
        '',
        '═══════════════════════════════════════',
        '  END FILE — AUTO-DESTRUCT ON CLOSE',
        '═══════════════════════════════════════',
        '',
        'Permanent buff unlocked: All future runs start with',
        '+5% Hull, +5% Power, +1 Repair Kit.'
      ]
    }
  };

  // ---- Story Scenarios (campaign pivots) ----
  const STORY_SCENARIOS = {
    stage2Directive: {
      stage: 2,
      onceFlag: 'story_stage_2',
      name: 'Recovered Mission Directive',
      narrative: [
        'ARCHIVE FRAGMENT RECOVERED',
        'Hadal-6 primary objective: investigate non-natural deep signal source.',
        'Secondary objective: specimen retrieval and isolation.',
        'Crew-facing brief did not include full mission parameters.',
        '',
        'How do you proceed?'
      ],
      choices: [
        {
          label: 'Tell The Crew The Truth',
          outcomeText: 'Full directive disclosed. Trust rises, but mission momentum slows.',
          effects: {
            track: { trust: 2, drill: -1 },
            flags: ['crew_truth_shared']
          }
        },
        {
          label: 'Keep Mission Details Classified',
          outcomeText: 'Compartmentalization maintained. Progress accelerates at a social cost.',
          effects: {
            track: { trust: -1, drill: 2 },
            flags: ['crew_in_the_dark'],
            delayedEcho: {
              label: 'Classified Echo',
              chip: 'ECHO: RUMOR CASCADE',
              log: 'Withheld directives resurface as rumor packets and fracture morale.',
              minCrises: 2,
              maxCrises: 4,
              effects: { track: { trust: -1 }, mutinyRisk: 1 }
            },
            schedule: [
              {
                crisisTypeId: 'crew_breakdown',
                stagesFromNow: 1,
                severity: 'Serious',
                description: 'Rumours spread through the station. A crew member snaps under secrecy pressure.'
              }
            ]
          }
        },
        {
          label: 'Transmit A Sanitized Brief',
          outcomeText: 'Partial truth issued. The crew remains functional, but doubts remain.',
          effects: {
            track: { trust: 1, signal: 1 },
            flags: ['brief_sanitized']
          }
        }
      ]
    },
    stage3QuarantineDoctrine: {
      stage: 3,
      onceFlag: 'story_stage_3',
      name: 'Containment Doctrine Breach',
      narrative: [
        'MEDICAL ALERT: SAMPLE CONTAINMENT FAILURE RISK',
        'Okafor reports cross-contamination in two storage trays.',
        'Vasquez recommends hard lockdown before spread.',
        'Chen warns lockdown will cripple repair routes.',
        '',
        'Set contamination doctrine:'
      ],
      choices: [
        {
          label: 'Hard Lockdown',
          outcomeText: 'Spread slowed, but movement restrictions create operational drag.',
          effects: {
            track: { trust: -1, drill: -1 },
            flags: ['hard_lockdown', 'zones_sealed'],
            schedule: [
              {
                crisisTypeId: 'crew_breakdown',
                stagesFromNow: 1,
                severity: 'Critical',
                description: 'Extended lockdown fractured crew stability. Breakdown risk spikes.'
              }
            ]
          }
        },
        {
          label: 'Targeted Isolation',
          outcomeText: 'Medical and security coordinate compartment-level isolation.',
          effects: {
            track: { trust: 1, signal: 1 },
            flags: ['targeted_isolation']
          }
        },
        {
          label: 'Keep Systems Open',
          outcomeText: 'Operations continue, but contamination risk grows in hidden pathways.',
          effects: {
            track: { drill: 2, trust: -1 },
            flags: ['containment_ignored'],
            schedule: [
              {
                crisisTypeId: 'containment_breach',
                stagesFromNow: 1,
                severity: 'Critical',
                description: 'Open-route doctrine let a specimen bypass containment and reach service shafts.'
              }
            ]
          }
        }
      ]
    },
    stage4SignalDoctrine: {
      stage: 4,
      onceFlag: 'story_stage_4',
      name: 'Signal Doctrine Vote',
      narrative: [
        'MISSION CONTROL REMAINS SILENT',
        'Signal strength now exceeds baseline by 340%.',
        'Kimura recommends direct protocol selection before further drift.',
        '',
        'Choose station doctrine:'
      ],
      choices: [
        {
          label: 'Signal Isolation Protocol',
          outcomeText: 'Hard isolation started. Systems stabilize, but information quality drops.',
          effects: {
            track: { signal: -2, trust: 1 },
            flags: ['signal_isolation'],
            schedule: [
              {
                crisisTypeId: 'signal_jamming',
                stagesFromNow: 1,
                severity: 'Critical',
                description: 'Isolation shielding failed under load. Interference floods every channel.'
              }
            ]
          }
        },
        {
          label: 'Controlled Contact Protocol',
          outcomeText: 'Measured contact authorized. Data quality improves, and so does risk exposure.',
          effects: {
            track: { signal: 2, drill: 1 },
            flags: ['controlled_contact']
          }
        },
        {
          label: 'Full Interface Authorization',
          outcomeText: 'Full interface accepted. The station responds faster, but command authority fractures.',
          effects: {
            track: { signal: 3, trust: -2 },
            flags: ['signal_embraced'],
            delayedEcho: {
              label: 'Interface Echo',
              chip: 'ECHO: COMMAND BLEED',
              log: 'Signal interface bleed causes delayed command collisions across subsystems.',
              minCrises: 2,
              maxCrises: 4,
              effects: { power: -6, track: { signal: 1 } }
            },
            activateUnresponsive: true
          }
        }
      ]
    },
    stage5MutinyRisk: {
      stage: 5,
      onceFlag: 'story_stage_5',
      name: 'Command Fracture',
      narrative: [
        'INTERNAL BRIEF LEAK DETECTED',
        'Crew discovered portions of the withheld mission archive.',
        'Security warns of command fragmentation.',
        'Okafor requests immediate open council.',
        '',
        'How do you respond to fracture risk?'
      ],
      choices: [
        {
          label: 'Hold Open Council',
          outcomeText: 'Command legitimacy improves, but response tempo slows.',
          effects: {
            track: { trust: 2, drill: -1 },
            flags: ['open_council'],
            schedule: [
              {
                crisisTypeId: 'navigation_failure',
                stagesFromNow: 1,
                severity: 'Serious',
                description: 'Council session delayed routine calibration. Navigation drift emerged during debate.'
              }
            ]
          }
        },
        {
          label: 'Enforce Command Chain',
          outcomeText: 'Order is restored by force. Compliance rises, resentment rises faster.',
          effects: {
            track: { trust: -2, drill: 1 },
            flags: ['command_crackdown'],
            activateUnresponsive: true
          }
        },
        {
          label: 'Split Authority By Wing',
          outcomeText: 'Autonomy granted by department. Local control helps, cohesion drops.',
          effects: {
            track: { trust: 0, drill: 1, signal: 1 },
            flags: ['split_authority'],
            delayedEcho: {
              label: 'Split Echo',
              chip: 'ECHO: PROTOCOL COLLISION',
              log: 'Wing-level authority creates delayed protocol collisions in command buses.',
              minCrises: 2,
              maxCrises: 4,
              effects: { track: { trust: -1 }, power: -4 }
            },
            schedule: [
              {
                crisisTypeId: 'comms_blackout',
                stagesFromNow: 0,
                severity: 'Critical',
                description: 'Decentralized control produced protocol mismatch. Comms relay collapsed.'
              }
            ]
          }
        }
      ]
    },
    stage6FinalDoctrine: {
      stage: 6,
      onceFlag: 'story_stage_6',
      name: 'Endgame Directive',
      narrative: [
        'FINAL DECISION WINDOW',
        'Hadal-6 structural margin is limited.',
        'The drill can attempt one final operation.',
        'Ascent trajectory remains possible, but shrinking.',
        '',
        'Commit to one doctrine for campaign endgame:'
      ],
      choices: [
        {
          label: 'Emergency Ascent',
          outcomeText: 'Ascent preparation prioritized over all research objectives.',
          effects: {
            track: { trust: 2, drill: -2, signal: -1 },
            flags: ['ending_ascent']
          }
        },
        {
          label: 'Complete The Extraction',
          outcomeText: 'All remaining capacity redirected into mission completion.',
          effects: {
            track: { drill: 3, trust: -1 },
            flags: ['ending_extraction'],
            schedule: [
              {
                crisisTypeId: 'pressure_rupture',
                stagesFromNow: 0,
                severity: 'Cascading',
                description: 'Final extraction overloaded the bay. Structural rupture now.'
              }
            ]
          }
        },
        {
          label: 'Open Channel Zero',
          outcomeText: 'Direct channel opened. The station and signal begin synchronizing.',
          effects: {
            track: { signal: 3, trust: -2, drill: 1 },
            flags: ['ending_communion', 'signal_embraced'],
            activateUnresponsive: true
          }
        }
      ]
    }
  };

  // ---- Crisis Narrative Variants (Section 6) ----
  // Structured lookup: base description + flag-keyed variants replace string concatenation
  const CRISIS_NARRATIVES = {
    navigation_failure: {
      base: 'Primary navigation array offline. Station drift imminent.',
      variants: {
        anchor_deployed: 'Emergency anchor is holding, but nav array is offline. Drift is slower but uncorrected.',
        reactor_shutdown_manual: 'Navigation systems struggling on backup power after the manual reactor shutdown.'
      }
    },
    comms_blackout: {
      base: 'All surface communication severed. Cause unknown.',
      variants: {
        zones_sealed: 'Sealed zones are blocking internal relay nodes. External comms completely dead.'
      }
    },
    reactor_overload: {
      base: 'Core temperature exceeding safe limits. Meltdown trajectory detected.',
      variants: {
        reactor_shutdown_manual: 'The reactor never fully recovered from the last manual shutdown. Core temperature climbing again.',
        reactor_heat_vented: 'Residual heat from the earlier vent is compounding. The core is running hotter than it should.',
        engine_bay_evacuated: 'Engine Bay is partially evacuated. Response to the overload will be slower.'
      }
    },
    coolant_leak: {
      base: 'Coolant breach in primary loop. Toxic vapour spreading.',
      variants: {
        toxins_vented: 'Previous toxic vent weakened the coolant seals. New breach detected in the same line.',
        engine_bay_evacuated: 'With Engine Bay evacuated, the leak went undetected longer than it should have.'
      }
    },
    infection_outbreak: {
      base: 'Unknown deep-sea pathogen detected in crew quarters. Spreading fast.',
      variants: {
        toxins_vented: 'Compromised air filtration from the earlier toxic vent is accelerating pathogen spread.',
        air_vents_sealed: 'Previously sealed vents are slowing airborne spread. A small mercy.',
        sector_quarantined: 'The quarantined sector contained the initial strain, but a new vector has emerged.'
      }
    },
    crew_breakdown: {
      base: 'Crew member experiencing severe isolation psychosis. Becoming erratic.',
      variants: {
        zones_sealed: 'Sealed zones are amplifying claustrophobia. The crew is on edge.',
        sedative_used: 'The previous sedative use has made the crew wary. Trust is eroding.',
        compartment_locked: 'The locked compartment from the last breakdown is a constant reminder. Morale is fragile.'
      }
    },
    containment_breach: {
      base: 'Biological sample containment compromised. Unknown organism loose.',
      variants: {
        zones_evacuated: 'The organism has spread into previously evacuated zones. More ground to cover.',
        cryo_deployed: 'Frozen sections from the previous cryo deployment are slowing the breach.',
        sector_quarantined: 'Quarantine protocols are partially holding, but the organism is adapting.'
      }
    },
    oxygen_failure: {
      base: 'Primary O2 recycler offline. Breathable air depleting.',
      variants: {
        toxins_vented: 'Residual toxins in the air system are accelerating O2 depletion.',
        air_vents_sealed: 'Sealed air vents are restricting emergency O2 distribution.',
        zones_sealed: 'Sealed zones are creating pockets of dead air. Recycler failure makes it critical.'
      }
    },
    pressure_rupture: {
      base: 'Hull breach in drill bay. Ocean pushing in at 1,100 atmospheres.',
      variants: {
        drill_bay_abandoned: 'With Drill Bay abandoned, the breach was detected late. Water is already ankle-deep.',
        anchor_deployed: 'The emergency anchor is adding lateral stress to the hull near the breach point.'
      }
    },
    signal_jamming: {
      base: 'Massive geological interference detected. All signals degraded.',
      variants: {
        reactor_shutdown_manual: 'Low power from the manual shutdown is limiting our ability to filter the interference.'
      }
    }
  };

  const INFECTED_CLUE_LINES = {
    engineer: [
      'CHEN: "I already ran that repair once. Why are there two timestamps?"',
      'The engineer finishes a sentence before the diagnostic prompt appears.',
      'CHEN: "The drill pattern is speaking in complete loops now."'
    ],
    medic: [
      'OKAFOR: "Blood chemistry drifted again. Mine included. That should not be possible."',
      'Medical logs show Okafor entering quarantine before she was seen leaving it.',
      'OKAFOR: "The pathogen recognizes voices now."'
    ],
    security: [
      'VASQUEZ: "I checked that corridor twice. Footsteps still behind me."',
      'Security cam confirms Vasquez in two sectors less than a second apart.',
      'VASQUEZ: "The lock listened when I whispered. Not when I keyed it."'
    ],
    systems: [
      'KIMURA: "The signal answered with my own credential hash."',
      'Systems logs show Kimura issuing commands from an offline terminal.',
      'KIMURA: "There are two of my voices in the comm buffer."'
    ]
  };

  function maybeInjectArcCrisis(s, localRecent = []) {
    const queuedIds = localRecent.map(c => (c && c.type && c.type.id ? c.type.id : null)).filter(Boolean);
    const stage = s.stage || 1;
    const trust = GameState.getTrack('trust');
    const signal = GameState.getTrack('signal');
    const mutinyRisk = GameState.getMutinyRisk();
    const infectedRole = GameState.getInfectedRole();
    const infectedAlive = infectedRole && s.crew[infectedRole] && s.crew[infectedRole].status !== 'dead';

    // Mutiny arc
    if (stage >= 3 && trust <= 2 && mutinyRisk >= 4 && !GameState.hasFlag('mutiny_coordinated_seen') && !queuedIds.includes('coordinated_refusal')) {
      if (Math.random() < 0.55) {
        GameState.setFlag('mutiny_coordinated_seen', true);
        GameState.setFlag('mutiny_whispers', true);
        return { typeId: 'coordinated_refusal', severity: stage >= 5 ? 'Critical' : 'Serious' };
      }
    }

    if (stage >= 4 && mutinyRisk >= 5 && GameState.hasFlag('mutiny_coordinated_seen') && !GameState.hasFlag('mutiny_lockout_seen') && !queuedIds.includes('command_lockout_attempt')) {
      if (Math.random() < 0.5) {
        GameState.setFlag('mutiny_lockout_seen', true);
        return { typeId: 'command_lockout_attempt', severity: stage >= 5 ? 'Critical' : 'Serious' };
      }
    }

    if (stage >= 5 && mutinyRisk >= 6 &&
      (GameState.hasFlag('mutiny_full_break') || GameState.hasFlag('mutiny_lockout_attempt') || GameState.hasFlag('mutiny_brutal_suppression')) &&
      !GameState.hasFlag('mutiny_endgame_seen') &&
      !queuedIds.includes('mutiny_endgame')) {
      if (Math.random() < 0.45) {
        GameState.setFlag('mutiny_endgame_seen', true);
        return { typeId: 'mutiny_endgame', severity: 'Cascading' };
      }
    }

    // Impostor arc
    if (infectedAlive && signal >= 7 && stage >= 4 && !GameState.hasFlag('impostor_identity_breach_seen') && !queuedIds.includes('identity_breach_detected')) {
      if (Math.random() < 0.5) {
        GameState.setFlag('impostor_identity_breach_seen', true);
        return { typeId: 'identity_breach_detected', severity: stage >= 6 ? 'Cascading' : 'Critical' };
      }
    }

    if (infectedAlive && GameState.hasFlag('impostor_ignored') && stage >= 5 && !GameState.hasFlag('impostor_sabotage_forced') && !queuedIds.includes('impostor_sabotage')) {
      if (Math.random() < 0.35) {
        GameState.setFlag('impostor_sabotage_forced', true);
        return { typeId: 'impostor_sabotage', severity: 'Cascading' };
      }
    }

    return null;
  }

  function generateCrisis(forcedTypeId, forcedSeverity, forcedDescription, localRecent = []) {
    const s = GameState.get();
    let finalForcedTypeId = forcedTypeId;
    let finalForcedSeverity = forcedSeverity;
    let finalForcedDescription = forcedDescription;

    // Arc injection hook: mutiny / impostor bespoke crises (rare, condition-gated).
    if (!finalForcedTypeId) {
      const injected = maybeInjectArcCrisis(s, localRecent);
      if (injected) {
        finalForcedTypeId = injected.typeId;
        finalForcedSeverity = injected.severity || finalForcedSeverity;
        finalForcedDescription = injected.description || finalForcedDescription;
      }
    }

    // Select crisis type — use forced type if provided, else adaptive weighting
    let type;
    if (finalForcedTypeId) {
      type = CRISIS_TYPES.find(t => t.id === finalForcedTypeId) || selectCrisisType(s, localRecent);
    } else {
      type = selectCrisisType(s, localRecent);
    }

    // Select severity — use forced severity if provided
    const severity = finalForcedSeverity || selectSeverity(s);

    // Select complication (none in stage 1)
    const complication = selectComplication(s);

    // Build crisis object
    let timeLimit = GameState.SEVERITY_TIMERS[severity];
    let hullDamage = GameState.SEVERITY_DAMAGE[severity].hull;
    let powerDrain = GameState.SEVERITY_DAMAGE[severity].power;
    let injuryRisk = severity === 'Minor' ? 10 : severity === 'Serious' ? 25 : severity === 'Critical' ? 40 : 55;
    let actionLockCount = 0;

    // Apply crew upgrades
    if (type.requiredRole === 'systems' && GameState.crewHasUpgrade('systems', 'rerouted_comms')) {
      // Reduce severity by one level for comms crises
      const idx = GameState.SEVERITY_LEVELS.indexOf(severity);
      if (idx > 0) {
        const reducedSeverity = GameState.SEVERITY_LEVELS[idx - 1];
        timeLimit = GameState.SEVERITY_TIMERS[reducedSeverity];
        hullDamage = GameState.SEVERITY_DAMAGE[reducedSeverity].hull;
        powerDrain = GameState.SEVERITY_DAMAGE[reducedSeverity].power;
      }
    }

    if (type.requiredRole === 'engineer' && GameState.crewHasUpgrade('engineer', 'fast_repair')) {
      timeLimit = Math.round(timeLimit * 1.2); // 20% more time
    }

    if ((type.id === 'infection_outbreak') && GameState.crewHasUpgrade('medic', 'antigen')) {
      timeLimit += 15;
    }

    if (type.requiredRole === 'security' && GameState.crewHasUpgrade('security', 'rapid_response')) {
      timeLimit += 10;
    }

    if (GameState.crewHasUpgrade('engineer', 'reinforced_bulkhead')) {
      hullDamage = Math.max(0, hullDamage - 5);
    }

    if (GameState.crewHasUpgrade('medic', 'field_medic')) {
      injuryRisk = Math.max(0, injuryRisk - 15);
    }

    const crisis = {
      id: type.id + '_' + Date.now(),
      type: type,
      severity,
      zone: type.zone,
      name: type.name,
      description: finalForcedDescription || (type.narrativeLines
        ? type.narrativeLines[Math.floor(Math.random() * type.narrativeLines.length)]
        : type.description),
      requiredRole: type.requiredRole,
      timeLimit: Math.max(10, timeLimit),
      hullDamage,
      powerDrain,
      injuryRisk,
      actionLockCount,
      complication: null,
      actions: buildActions(type, s),
      flavourResolve: type.flavourResolve,
      flavourFail: type.flavourFail,
      resolved: false
    };

    // Apply complication
    if (complication) {
      crisis.complication = complication;
      complication.effect(crisis);
      crisis.timeLimit = Math.max(10, crisis.timeLimit);
    }

    // Apply consequence flag modifiers
    applyFlagModifiers(crisis);

    // ---- Compromised zone effects ----
    const zoneCompromise = GameState.getZoneCompromise(crisis.zone);
    if (zoneCompromise) {
      crisis.compromised = true;
      crisis.compromiseLevel = zoneCompromise.level;
      // Increase severity based on compromise level
      crisis.hullDamage += zoneCompromise.level * 5;
      crisis.timeLimit = Math.max(10, crisis.timeLimit - zoneCompromise.level * 3);
      crisis.injuryRisk += zoneCompromise.level * 8;
      // Lock an additional action in severely compromised zones
      if (zoneCompromise.level >= 2) {
        crisis.actionLockCount = Math.max(crisis.actionLockCount, 1);
      }
    }

    // ---- Signal anomaly system ----
    const signalLevel = GameState.getTrack('signal');
    if (signalLevel >= 7) {
      // High signal: strange things happen to crises
      applySignalAnomaly(crisis, signalLevel, s);
    }

    // Low power lock
    if (s.power < 20) {
      crisis.actionLockCount = Math.max(crisis.actionLockCount, 2);
    }

    // Meta upgrade: crisis_intel adds +3s to time limit
    if (GameState.hasUpgrade('crisis_intel')) {
      crisis.timeLimit = crisis.timeLimit + 3;
    }

    applyRelationshipCrisisModifiers(crisis, s);
    applyMutinyPressure(crisis, s);
    applyImpostorClues(crisis, s);
    applyWeeklyMutatorToCrisis(crisis, s);
    applyMetaCrisisModifiers(crisis, s);

    return crisis;
  }

  function applyMetaCrisisModifiers(crisis, s) {
    if (!crisis || !crisis.type) return;
    if (crisis.type.id === 'pressure_rupture' && GameState.hasUpgrade('reinforced_glass')) {
      // Mark as eligible only. Consumption happens when the crisis actually starts.
      crisis.reinforcedGlassCandidate = true;
    }
  }

  // ---- Signal Anomaly Effects ----
  function applySignalAnomaly(crisis, signalLevel, s) {
    crisis.signalAnomaly = true;

    // At signal 7-8: description glitches, minor stat changes
    // At signal 9-10: hallucinated actions, major weirdness

    // Glitch the description
    const glitchPrefixes = [
      'The instruments are wrong. They must be wrong. ',
      'This crisis feels... familiar. Like it already happened. ',
      'The signal pulses in time with the alarms. ',
      'Something in the walls is resonating. ',
      'The crew reports hearing whispers between the alarms. '
    ];
    crisis.description = glitchPrefixes[Math.floor(Math.random() * glitchPrefixes.length)] + crisis.description;

    // Stat distortion
    crisis.timeLimit = Math.max(10, crisis.timeLimit + (Math.random() > 0.5 ? 5 : -5));
    crisis.hullDamage += Math.floor(Math.random() * 6) - 2; // -2 to +3
    crisis.hullDamage = Math.max(5, crisis.hullDamage);

    // At very high signal (9+): inject a hallucinated action
    if (signalLevel >= 9 && crisis.actions.length >= 4) {
      const hallucinationIndex = Math.floor(Math.random() * crisis.actions.length);
      const original = crisis.actions[hallucinationIndex];
      crisis.actions[hallucinationIndex] = {
        ...original,
        label: getHallucinatedLabel(),
        sublabel: 'The signal suggests this. Trust it?',
        resolveText: 'The action worked — but not the way you expected. The signal knew.',
        trackNudge: { trust: 0, drill: 0, signal: 1 },
        hallucinated: true
      };
    }
  }

  function getHallucinatedLabel() {
    const labels = [
      'Listen to the Deep',
      'Follow the Signal',
      'Open Channel Zero',
      'Reverse Polarity (Signal)',
      'Let It In',
      'Trust the Pattern'
    ];
    return labels[Math.floor(Math.random() * labels.length)];
  }

  function applyRelationshipCrisisModifiers(crisis, s) {
    if (!crisis.requiredRole) return;
    const rel = GameState.getRelationship(crisis.requiredRole);

    if (rel >= 8) {
      crisis.timeLimit += 4;
      crisis.injuryRisk = Math.max(0, crisis.injuryRisk - 10);
    } else if (rel <= 3) {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 4);
      crisis.injuryRisk += 10;
    }

    // If required role is dead, relationship modifiers are irrelevant.
    if (s.crew[crisis.requiredRole] && s.crew[crisis.requiredRole].status === 'dead') {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 2);
    }

    const strictFlag = `strict_orders_${crisis.requiredRole}`;
    if (GameState.hasFlag(strictFlag)) {
      crisis.timeLimit += 3;
      GameState.setFlag(strictFlag, false);
    }
  }

  function applyMutinyPressure(crisis, s) {
    const mutinyRisk = GameState.getMutinyRisk();
    const trust = GameState.getTrack('trust');
    if (mutinyRisk >= 4 && trust <= 3) {
      crisis.description = `Crew tension rising: ${crisis.description}`;
      if (crisis.requiredRole) {
        crisis.injuryRisk += 5;
      }
    }

    if (mutinyRisk >= 7 && (crisis.type.id === 'crew_breakdown' || crisis.type.id === 'coordinated_refusal')) {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
      crisis.hullDamage += 4;
    }
  }

  function applyImpostorClues(crisis, s) {
    const infectedRole = GameState.getInfectedRole();
    if (!infectedRole) return;
    const infected = s.crew[infectedRole];
    if (!infected || infected.status === 'dead') return;

    if (crisis.requiredRole === infectedRole && Math.random() < 0.55) {
      const cluePool = INFECTED_CLUE_LINES[infectedRole] || [];
      if (cluePool.length > 0) {
        const clue = cluePool[Math.floor(Math.random() * cluePool.length)];
        crisis.description = `${clue} ${crisis.description}`;
      }
      // Compromised crew can appear eerily effective but unstable.
      crisis.timeLimit += 2;
      crisis.injuryRisk = Math.max(0, crisis.injuryRisk - 4);
      crisis.signalHint = true;
    }
  }

  function applyWeeklyMutatorToCrisis(crisis, s) {
    const wm = s && s.weeklyMutator;
    if (!wm || !wm.enabled || !Array.isArray(wm.modifiers)) return;

    const ids = wm.modifiers.map(mod => mod.id);

    if (ids.includes('storm_front')) {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 4);
      crisis.injuryRisk += 6;
    }
    if (ids.includes('thin_air')) {
      if (crisis.zone === 'Life Support') {
        crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
        crisis.hullDamage += 4;
      } else {
        crisis.oxygenPenalty = 3;
      }
    }
    if (ids.includes('echo_lure')) {
      if (crisis.type.id === 'signal_jamming' || crisis.type.id === 'comms_blackout') {
        crisis.hullDamage += 5;
        crisis.timeLimit = Math.max(10, crisis.timeLimit - 3);
      }
    }
    if (ids.includes('discipline_drift') && GameState.getTrack('trust') <= 4) {
      crisis.injuryRisk += 5;
    }
    if (ids.includes('volatile_grid') && crisis.zone === 'Engine Bay') {
      crisis.powerDrain += 4;
    }
  }

  function applyFlagModifiers(crisis) {
    const crisisId = crisis.type.id || crisis.type;
    const narratives = CRISIS_NARRATIVES[crisisId];

    // ---- Apply description variants from structured narratives ----
    if (narratives) {
      // Collect all applicable variant descriptions
      const appliedVariants = [];
      for (const [flagName, variantText] of Object.entries(narratives.variants || {})) {
        if (GameState.hasFlag(flagName)) {
          appliedVariants.push(variantText);
        }
      }
      // If any variants apply, use the first matching one as the description modifier
      // (keeps it clean — one variant modifies the description, stats stack separately)
      if (appliedVariants.length > 0) {
        crisis.description = appliedVariants[0];
      }
    }

    // ---- Stat modifiers based on flags (unchanged logic, no string concat) ----

    // Reactor heat was vented: future Engine Bay crises have higher injury risk
    if (GameState.hasFlag('reactor_heat_vented') && crisis.zone === 'Engine Bay') {
      crisis.injuryRisk += 15;
    }

    // Reactor was manually shut down: power crises are worse
    if (GameState.hasFlag('reactor_shutdown_manual') && crisisId === 'reactor_overload') {
      crisis.hullDamage += 5;
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
    }

    // Toxins were vented: oxygen crises are worse, infection crises more likely to spread
    if (GameState.hasFlag('toxins_vented')) {
      if (crisisId === 'oxygen_failure') {
        crisis.timeLimit = Math.max(10, crisis.timeLimit - 8);
      }
      if (crisisId === 'infection_outbreak') {
        crisis.injuryRisk += 10;
      }
    }

    // Air vents were sealed: oxygen crises are worse, but infection containment improved
    if (GameState.hasFlag('air_vents_sealed')) {
      if (crisisId === 'oxygen_failure') {
        crisis.hullDamage += 5;
      }
      if (crisisId === 'infection_outbreak') {
        crisis.injuryRisk = Math.max(0, crisis.injuryRisk - 10);
      }
    }

    // Zones were evacuated: containment crises are harder, organism has more ground
    if (GameState.hasFlag('zones_evacuated') && crisisId === 'containment_breach') {
      crisis.hullDamage += 8;
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
    }

    // Drill bay abandoned: pressure ruptures worse (no crew stationed)
    if (GameState.hasFlag('drill_bay_abandoned') && crisisId === 'pressure_rupture') {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 10);
    }

    // Engine bay evacuated: engineering crises slower response
    if (GameState.hasFlag('engine_bay_evacuated') && crisis.zone === 'Engine Bay') {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
    }

    // Multiple desperate measures: station morale drops, all crises slightly harder
    const desperateCount = GameState.getFlag('desperate_measures') || 0;
    if (desperateCount >= 3) {
      crisis.injuryRisk += 5;
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 3);
    }

    // Zones sealed: crew breakdown more likely / worse
    if (GameState.hasFlag('zones_sealed') && crisisId === 'crew_breakdown') {
      crisis.injuryRisk += 15;
    }

    // Cryo deployed previously: containment uses less time (frozen sections)
    if (GameState.hasFlag('cryo_deployed') && crisisId === 'containment_breach') {
      crisis.timeLimit += 5;
    }

    // ---- Disable specific actions based on flags ----
    if (GameState.hasFlag('anchor_deployed')) {
      crisis.actions.forEach(a => {
        if (a.label === 'Emergency Anchor') {
          a.available = false;
          a.locked = true;
          a.sublabel = 'Anchor already deployed — unavailable';
        }
      });
    }

    if (GameState.hasFlag('drill_bay_abandoned')) {
      crisis.actions.forEach(a => {
        if (a.label === 'Evacuate and Vent') {
          a.available = false;
          a.locked = true;
          a.sublabel = 'Drill Bay already abandoned';
        }
      });
    }

    // Comms reboot gap: next crisis after comms blackout has reduced time
    if (GameState.hasFlag('comms_reboot_gap')) {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
      GameState.setFlag('comms_reboot_gap', false); // one-time effect
    }

    // Surface abandoned: crew breakdown crises are more severe (isolation)
    if (GameState.hasFlag('surface_abandoned') && crisisId === 'crew_breakdown') {
      crisis.injuryRisk += 10;
      crisis.hullDamage += 3;
    }

    // Coolant crosslinked: coolant leak crises cascade harder
    if (GameState.hasFlag('coolant_crosslinked') && crisisId === 'coolant_leak') {
      crisis.hullDamage += 5;
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
    }

    // Pathogen exposure: infection outbreaks are worse
    if (GameState.hasFlag('pathogen_exposure') && crisisId === 'infection_outbreak') {
      crisis.injuryRisk += 10;
      crisis.hullDamage += 3;
    }

    // Signal embraced: all signal-related effects amplified
    if (GameState.hasFlag('signal_embraced') && crisisId === 'signal_jamming') {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 8);
      crisis.hullDamage += 5;
    }

    // Crew kept in the dark: psychological incidents are more dangerous.
    if (GameState.hasFlag('crew_in_the_dark') && crisisId === 'crew_breakdown') {
      crisis.injuryRisk += 12;
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 4);
    }

    // Hard lockdown strains life support and morale.
    if (GameState.hasFlag('hard_lockdown')) {
      if (crisisId === 'oxygen_failure') {
        crisis.timeLimit = Math.max(10, crisis.timeLimit - 4);
      }
      if (crisisId === 'crew_breakdown') {
        crisis.injuryRisk += 8;
      }
    }

    // Ignored containment introduces a wider latent hazard.
    if (GameState.hasFlag('containment_ignored')) {
      if (crisisId === 'infection_outbreak' || crisisId === 'containment_breach') {
        crisis.hullDamage += 5;
        crisis.injuryRisk += 10;
      }
    }

    // Targeted isolation improves outbreak handling slightly.
    if (GameState.hasFlag('targeted_isolation') && crisisId === 'infection_outbreak') {
      crisis.injuryRisk = Math.max(0, crisis.injuryRisk - 8);
    }

    // Crackdown keeps order short-term but increases violent outcomes.
    if (GameState.hasFlag('command_crackdown') && crisisId === 'crew_breakdown') {
      crisis.hullDamage += 4;
      crisis.injuryRisk += 15;
    }

    // Split authority creates protocol mismatch in command-and-control crises.
    if (GameState.hasFlag('split_authority') && (crisisId === 'comms_blackout' || crisisId === 'navigation_failure')) {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 5);
      crisis.hullDamage += 4;
    }

    // Mutiny arc modifiers
    if (GameState.hasFlag('mutiny_full_break') && !['coordinated_refusal', 'command_lockout_attempt', 'mutiny_endgame'].includes(crisisId)) {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 3);
      crisis.injuryRisk += 6;
    }

    if (GameState.hasFlag('mutiny_shared_control')) {
      crisis.timeLimit = Math.max(10, crisis.timeLimit - 2);
    }

    if (GameState.hasFlag('mutiny_partial_lockout')) {
      crisis.actions.forEach(action => {
        const trustPenalty = action.trackNudge && action.trackNudge.trust < 0;
        const ruthlessLabel = /force|purge|martial|lockdown|compartment/i.test(action.label || '');
        if ((trustPenalty || ruthlessLabel) && action.available && !action.locked) {
          action.available = false;
          action.locked = true;
          action.sublabel = 'Crew charter vetoed this action';
        }
      });

      const hasAvailable = crisis.actions.some(a => a.available && !a.locked);
      if (!hasAvailable && crisis.actions[0]) {
        crisis.actions[0].available = true;
        crisis.actions[0].locked = false;
      }
    }
  }

  function getCrisisTypeWeights(s, localRecent = []) {
    const runRecent = GameState.getRecentCrises().slice(-3);
    const queueRecent = localRecent.slice(-3).map(c => ({
      type: c && c.type && c.type.id ? c.type.id : null,
      zone: c ? c.zone : null
    }));
    const recent = runRecent.concat(queueRecent).filter(r => r.type && r.zone);
    const last = recent.length > 0 ? recent[recent.length - 1] : null;

    const weights = CRISIS_TYPES.map(type => {
      if (type.hidden) {
        return { type, weight: 0 };
      }

      let weight = 10; // base weight

      // Adaptive weighting based on game state
      if (s.oxygen < 30 && type.zone === 'Life Support') weight += 20;
      if (s.hull < 40 && (type.id === 'pressure_rupture' || type.id === 'reactor_overload')) weight += 15;
      if (s.power < 40 && type.zone === 'Engine Bay') weight += 15;

      // Story doctrine weighting (branch consequences)
      if (GameState.hasFlag('crew_in_the_dark') && type.id === 'crew_breakdown') weight += 14;
      if (GameState.hasFlag('hard_lockdown')) {
        if (type.id === 'oxygen_failure') weight += 8;
        if (type.id === 'crew_breakdown') weight += 10;
      }
      if (GameState.hasFlag('containment_ignored')) {
        if (type.id === 'infection_outbreak' || type.id === 'containment_breach') weight += 16;
      }
      if (GameState.hasFlag('targeted_isolation') && type.id === 'infection_outbreak') {
        weight = Math.max(3, weight - 5);
      }
      if (GameState.hasFlag('open_council') && type.id === 'crew_breakdown') {
        weight = Math.max(3, weight - 6);
      }
      if (GameState.hasFlag('command_crackdown') && type.id === 'crew_breakdown') {
        weight += 12;
      }
      if (GameState.hasFlag('split_authority') && (type.id === 'comms_blackout' || type.id === 'navigation_failure')) {
        weight += 10;
      }
      if (GameState.hasFlag('controlled_contact') && type.id === 'signal_jamming') {
        weight += 8;
      }
      if (GameState.hasFlag('signal_isolation') && type.id === 'signal_jamming') {
        weight = Math.max(3, weight - 6);
      }

      // Anti-repetition weighting: avoid repeated zone/type patterns.
      const sameZoneCount = recent.filter(r => r.zone === type.zone).length;
      const sameTypeCount = recent.filter(r => r.type === type.id).length;
      if (last && last.type === type.id) weight *= 0.25;
      if (sameZoneCount >= 2) weight *= 0.4;
      else if (sameZoneCount === 1) weight *= 0.7;
      if (sameTypeCount >= 1) weight *= 0.6;

      // If crew < 2, disable breakdown, increase mechanical failures
      if (GameState.getAliveCrewCount() < 2) {
        if (type.id === 'crew_breakdown') weight = 0;
        if (type.requiredRole === 'engineer') weight += 10;
      }

      // Disable crises that require dead crew roles (makes game unplayable)
      // Actually, keep them — the player has to deal with missing crew
      // But reduce weight for crises requiring unavailable crew
      const crew = s.crew[type.requiredRole];
      if (crew && crew.status === 'dead') {
        weight = Math.max(2, weight - 5); // Still possible, just harder
      }

      weight = Math.max(0.5, weight);
      return { type, weight };
    });
    return weights;
  }

  function selectCrisisType(s, localRecent = []) {
    const weights = getCrisisTypeWeights(s, localRecent);
    return weightedRandom(weights);
  }

  function pickForecastHint(type) {
    const hints = type && Array.isArray(type.forecastHints) ? type.forecastHints : [];
    if (hints.length === 0) return 'Anomalous readings rising.';
    return hints[Math.floor(Math.random() * hints.length)];
  }

  function getForecastTease(localRecent = []) {
    const s = GameState.get();
    const weighted = getCrisisTypeWeights(s, localRecent)
      .filter(entry => entry && entry.type && !entry.type.hidden && entry.weight > 0)
      .sort((a, b) => b.weight - a.weight);

    if (weighted.length === 0) {
      return { likely: [], wildcard: null };
    }

    const topPool = weighted.slice(0, Math.min(5, weighted.length));
    const likely = shuffleActions(topPool.slice())
      .slice(0, Math.min(2, topPool.length))
      .map(entry => ({
        typeId: entry.type.id,
        name: entry.type.name,
        hint: pickForecastHint(entry.type),
        weight: entry.weight
      }));

    const wildcardPool = weighted.filter(entry => !likely.some(l => l.typeId === entry.type.id));
    const wildcardPick = wildcardPool.length > 0
      ? wildcardPool[Math.floor(Math.random() * Math.min(wildcardPool.length, 6))]
      : null;

    return {
      likely,
      wildcard: wildcardPick
        ? {
            typeId: wildcardPick.type.id,
            name: wildcardPick.type.name,
            hint: pickForecastHint(wildcardPick.type),
            weight: wildcardPick.weight
          }
        : null
    };
  }

  function getStageBossScenario(stage) {
    return STAGE_BOSS_SCENARIOS[stage] ? { ...STAGE_BOSS_SCENARIOS[stage] } : null;
  }

  function generateStageBossCrisis(stage, localRecent = []) {
    const scenario = STAGE_BOSS_SCENARIOS[stage];
    if (!scenario) return null;

    const crisis = generateCrisis(
      scenario.crisisTypeId,
      scenario.severity || 'Critical',
      scenario.description || null,
      localRecent
    );
    if (!crisis) return null;

    crisis.name = scenario.name || crisis.name;
    crisis.description = scenario.description || crisis.description;
    crisis.stageBoss = true;
    crisis.stageBossId = scenario.id;
    crisis.stageBossReward = scenario.reward || null;
    crisis.stageBossStage = stage;
    return crisis;
  }

  function selectSeverity(s) {
    const stage = s.stage;

    if (stage === 1) {
      // Minor/Serious only
      return Math.random() < 0.6 ? 'Minor' : 'Serious';
    }

    if (stage === 2) {
      const roll = Math.random();
      if (roll < 0.3) return 'Minor';
      if (roll < 0.65) return 'Serious';
      return 'Critical';
    }

    if (stage === 3) {
      const roll = Math.random();
      if (roll < 0.1) return 'Minor';
      if (roll < 0.35) return 'Serious';
      if (roll < 0.7) return 'Critical';
      return 'Cascading';
    }

    // Stage 4+
    if (s.hull < 25) {
      return 'Critical'; // Force last stand
    }
    const roll = Math.random();
    if (roll < 0.05) return 'Serious';
    if (roll < 0.45) return 'Critical';
    return 'Cascading';
  }

  function selectComplication(s) {
    if (s.stage < 2) return null;
    if (s.stage === 2 && Math.random() < 0.4) return null; // 40% chance no complication in stage 2

    // Stage 3+ always has complications
    const applicable = COMPLICATIONS.filter(c => {
      // Filter contextually relevant complications
      if (c.id === 'low_power' && s.power >= 40) return false;
      if (c.id === 'crew_in_medical') {
        const hasInjured = Object.values(s.crew).some(cr => cr.status === 'injured');
        if (!hasInjured) return false;
      }
      return true;
    });

    if (applicable.length === 0) return COMPLICATIONS[0]; // fallback
    return applicable[Math.floor(Math.random() * applicable.length)];
  }

  function buildActions(type, s) {
    const templates = ACTION_TEMPLATES[type.id] || [];
    const built = templates.map((t, i) => {
      const crewMember = t.roleRequired ? s.crew[t.roleRequired] : null;
      const crewActive = !t.roleRequired || (crewMember && crewMember.status === 'active');
      // Crew locked by a previous action (e.g. Manual Helm locks systems officer for 2 crises)
      const crewLocked = t.roleRequired && GameState.isCrewLocked(t.roleRequired);
      const available = crewActive && !crewLocked;

      return {
        index: i,
        label: t.label,
        sublabel: t.sublabel || '',
        roleRequired: t.roleRequired,
        roleName: t.roleRequired ? GameState.CREW_ROLES[t.roleRequired].name : null,
        // New explicit cost fields
        hullCost: t.hullCost || 0,
        powerCost: t.powerCost || 0,
        oxygenCost: t.oxygenCost || 0,
        supplyCost: t.supplyCost || null,
        injuryChance: t.injuryChance || 0,
        trackNudge: t.trackNudge || null,
        resolveText: t.resolveText || '',
        // Optional mechanic fields
        gamble: t.gamble || null,
        lockCrew: t.lockCrew || null,
        setFlags: t.setFlags || null,
        compromiseZone: t.compromiseZone || null,
        scheduleCrisis: t.scheduleCrisis || null,
        mutinyRiskDelta: typeof t.mutinyRiskDelta === 'number' ? t.mutinyRiskDelta : null,
        identityChoice: t.identityChoice || null,
        delayedEcho: t.delayedEcho || null,
        jackpotOutcomes: Array.isArray(t.jackpotOutcomes) ? t.jackpotOutcomes : null,
        executionGate: t.executionGate ? { ...t.executionGate } : { mode: 'tap' },
        // State
        available,
        lockedReason: crewLocked ? GameState.getCrewLockReason(t.roleRequired) : null,
        locked: false, // can be locked by low power / complications
        key: (i + 1).toString() // keyboard shortcut
      };
    });

    const shuffled = shuffleActions(built);
    const mapped = shuffled.map((action, idx) => ({
      ...action,
      index: idx,
      key: (idx + 1).toString()
    }));
    applyExecutionGates(type, mapped);
    applyActionBalancePressure(type, mapped, s);
    return mapped;
  }

  function estimateSupplyBurden(supplyCost) {
    if (!supplyCost || !supplyCost.type) return 0;
    const amount = supplyCost.amount === 'all'
      ? 3
      : Math.max(1, Number(supplyCost.amount || 1));
    const typeWeight = supplyCost.type === 'repairKit'
      ? 8
      : (supplyCost.type === 'medPack' ? 7 : (supplyCost.type === 'oxygenCanister' ? 6 : 5));
    return typeWeight * amount;
  }

  function estimateActionBurden(action) {
    if (!action) return 999;
    let score = 0;
    score += (Number(action.hullCost || 0) * 1.8);
    score += (Number(action.powerCost || 0) * 1.0);
    score += (Number(action.oxygenCost || 0) * 1.2);
    score += (Number(action.injuryChance || 0) * 0.35);
    score += estimateSupplyBurden(action.supplyCost);
    if (action.gamble) score += 6;
    if (action.delayedEcho) score += 4;
    if (action.executionGate && action.executionGate.mode === 'hold') score += 2;
    if (action.executionGate && action.executionGate.mode !== 'tap') score += 1;

    const nudge = action.trackNudge || {};
    if (Number(nudge.trust || 0) < 0) score += Math.abs(Number(nudge.trust)) * 7;
    if (Number(nudge.drill || 0) < 0) score += Math.abs(Number(nudge.drill)) * 3;
    if (Number(nudge.signal || 0) < 0) score += Math.abs(Number(nudge.signal)) * 3;
    if (Number(nudge.trust || 0) > 0) score -= Number(nudge.trust) * 2.5;
    return score;
  }

  function appendSublabelNote(action, note) {
    const current = String(action.sublabel || '').trim();
    if (!current) {
      action.sublabel = note;
      return;
    }
    if (current.includes(note)) return;
    action.sublabel = `${current} • ${note}`;
  }

  function applyActionBalancePressure(type, actions, s) {
    if (!type || !Array.isArray(actions) || actions.length < 3) return;
    if (!s || Number(s.stage || 1) < 2) return;

    const candidates = actions.filter(action => action && action.available && !action.locked);
    if (candidates.length < 3) return;

    const ranked = candidates
      .map(action => ({ action, burden: estimateActionBurden(action) }))
      .sort((a, b) => a.burden - b.burden);

    const best = ranked[0];
    const second = ranked[1];
    if (!best || !second) return;
    if (best.burden + 8 > second.burden) return;
    if (best.action.balanceAdjusted) return;

    const action = best.action;
    if (!action.gamble && !action.delayedEcho && !action.supplyCost) {
      action.delayedEcho = {
        label: 'Operational Debt',
        chip: 'ECHO: SYSTEM STRAIN',
        log: 'Fast-path stabilization masked latent system strain.',
        minCrises: 2,
        maxCrises: 3,
        effects: { power: -4 }
      };
      appendSublabelNote(action, 'Fast path seeds latent strain');
    } else if ((action.powerCost || 0) <= 10) {
      action.powerCost = Number(action.powerCost || 0) + 2;
      appendSublabelNote(action, '+2 power draw');
    } else {
      action.injuryChance = Number(action.injuryChance || 0) + 4;
      appendSublabelNote(action, 'Higher execution risk');
    }

    action.balanceAdjusted = true;
  }

  function isHighRiskPhysicalAction(typeId, action) {
    if (!PHYSICAL_CRISIS_IDS.has(typeId)) return false;
    return (action.injuryChance >= 20) || (action.hullCost >= 8) || !!action.gamble;
  }

  function applyExecutionGates(type, actions) {
    if (!type || !Array.isArray(actions)) return;

    const isSystemsOverrideCrisis = SYSTEMS_OVERRIDE_CRISIS_IDS.has(type.id);
    let systemsCandidates = [];

    actions.forEach(action => {
      if (isHighRiskPhysicalAction(type.id, action)) {
        action.executionGate = {
          mode: 'hold',
          holdMs: 3000,
          pauseMainTimer: false,
          fumble: true
        };
      }

      if (isSystemsOverrideCrisis && action.roleRequired === 'systems' && !action.locked && action.available) {
        systemsCandidates.push(action);
      }
    });

    // Drill-bay manual override path: pressure_rupture counterbalance uses grid calibration.
    if (type.id === 'pressure_rupture') {
      const drillOverride = actions.find(action => (action.label || '').toLowerCase().includes('counterbalance'));
      if (drillOverride) {
        drillOverride.executionGate = {
          mode: 'grid_calibration',
          miniGameMs: 2000,
          pauseMainTimer: true,
          fumble: true
        };
      }
    }

    if (systemsCandidates.length > 0 && Math.random() < 0.3) {
      const pick = systemsCandidates[Math.floor(Math.random() * systemsCandidates.length)];
      pick.executionGate = {
        mode: 'key_sequence',
        miniGameMs: 3000,
        keyCount: 5,
        pauseMainTimer: true,
        fumble: true
      };
    }
  }

  function applyActionLocks(crisis) {
    if (crisis.actionLockCount > 0) {
      // Lock actions from the end of the list first (last = most desperate)
      let locked = 0;
      for (let i = crisis.actions.length - 1; i >= 0 && locked < crisis.actionLockCount; i--) {
        if (!crisis.actions[i].locked) {
          crisis.actions[i].locked = true;
          crisis.actions[i].available = false;
          locked++;
        }
      }
    }
  }

  // ---- Action Resolution ----

  function resolveAction(crisis, actionIndex, opts = {}) {
    const s = GameState.get();
    const action = crisis.actions[actionIndex];

    if (!action || !action.available || action.locked) {
      return { success: false, message: 'Action unavailable.' };
    }

    if (opts && opts.gateFailed) {
      return resolveGateFailure(crisis, action, opts.gateMode || (action.executionGate && action.executionGate.mode));
    }

    // Shared control doctrine: crew council can countermand high-risk directives.
    if (GameState.hasFlag('mutiny_shared_control') && Math.random() < 0.12) {
      GameState.addLogEntry('CREW COUNCIL COUNTERMAND — directive blocked under shared-control charter.', 'warning');
      return {
        success: false,
        countermanded: true,
        message: 'Crew council countermanded this order under shared-control doctrine.'
      };
    }

    // The Unresponsive: 25% chance of countermand
    if (s.unresponsiveActive && Math.random() < 0.25) {
      GameState.addLogEntry('ACTION COUNTERMANDED — Station automation overrode crew order.', 'damage');
      return {
        success: false,
        countermanded: true,
        message: 'Station systems countermanded your order. The Unresponsive resists.'
      };
    }

    // ---- Trust refusal mechanic ----
    // Low trust (<=2): crew may refuse orders. Higher chance at trust 0-1.
    if (action.roleRequired) {
      const trust = GameState.getTrack('trust');
      const relationship = GameState.getRelationship(action.roleRequired);
      let refusalChance = 0;
      if (trust <= 0) refusalChance = 40;
      else if (trust <= 1) refusalChance = 25;
      else if (trust <= 2) refusalChance = 12;

      if (relationship <= 2) refusalChance += 12;
      else if (relationship <= 3) refusalChance += 6;
      else if (relationship >= 8) refusalChance -= 6;
      refusalChance = Math.max(0, refusalChance);

      if (refusalChance > 0 && Math.random() * 100 < refusalChance) {
        const crewName = s.crew[action.roleRequired] ? s.crew[action.roleRequired].name : 'Crew member';
        GameState.addLogEntry(`${crewName} refused the order. Trust is too low.`, 'warning');
        if (trust <= 2) {
          GameState.modifyMutinyRisk(1);
          GameState.setFlag('mutiny_whispers', true);
        }
        return {
          success: false,
          trustRefusal: true,
          refusedBy: action.roleRequired,
          message: `${crewName} refused. "No. Not after what you've done." Trust is broken.`
        };
      }
    }

    s.actionsUsedThisCrisis++;

    const result = {
      success: true,
      resolved: false,
      message: '',
      hullDamage: 0,
      powerDrain: 0,
      oxygenLoss: 0,
      crewInjured: null,
      crewKilled: null,
      gambleSuccess: null,
      jackpot: null,
      gateMode: opts && opts.gateMode ? opts.gateMode : null,
      gateSuccess: !!(opts && opts.gateSucceeded),
      gateFailed: false
    };

    // ---- Gamble mechanic ----
    if (action.gamble) {
      const roll = Math.random() * 100;
      if (roll < action.gamble.successChance) {
        // Gamble succeeded
        result.resolved = true;
        result.gambleSuccess = true;
        result.message = action.gamble.successText || action.resolveText;
        // Apply success bonuses
        if (action.gamble.successPowerGain) {
          GameState.modifyPower(action.gamble.successPowerGain);
        }
        if (action.gamble.successTrackNudge) {
          applyTrackNudge(action.gamble.successTrackNudge);
        }
      } else {
        // Gamble failed — apply fail costs
        result.resolved = true; // crisis is still "dealt with", just badly
        result.gambleSuccess = false;
        result.message = action.gamble.failText || 'The gamble failed.';
        const failHull = action.gamble.failHullCost || 0;
        if (failHull > 0) {
          result.hullDamage += failHull;
          GameState.modifyHull(-failHull);
        }
        // Fail injury check
        // Trust >= 7: crew coordination reduces gamble-fail injury chance by 40%
        let adjustedFailInjury = action.gamble.failInjuryChance || 0;
        const trustLvl = GameState.getTrack('trust');
        if (trustLvl >= 7) {
          adjustedFailInjury = adjustedFailInjury * 0.6;
        }
        const failRole = action.gamble.failInjuryRole || action.roleRequired;
        if (failRole) {
          const rel = GameState.getRelationship(failRole);
          if (rel >= 8) adjustedFailInjury *= 0.8;
          else if (rel <= 3) adjustedFailInjury *= 1.2;
        }
        if (adjustedFailInjury > 0 && Math.random() * 100 < adjustedFailInjury) {
          if (failRole) {
            const injured = GameState.injureCrew(failRole);
            if (injured) {
              result.crewInjured = failRole;
              result.message += ` ${s.crew[failRole].name} was injured.`;
            }
          }
        }
      }
    } else {
      // ---- Standard resolution (no gamble) ----
      result.resolved = true;
      result.message = action.resolveText || crisis.flavourResolve;
    }

    // ---- Apply explicit costs (always, even on gamble success) ----
    if (action.hullCost > 0) {
      result.hullDamage += action.hullCost;
      GameState.modifyHull(-action.hullCost);
    }
    if (action.powerCost > 0) {
      result.powerDrain += action.powerCost;
      GameState.modifyPower(-action.powerCost);
    }
    if (action.oxygenCost > 0) {
      result.oxygenLoss += action.oxygenCost;
      GameState.modifyOxygen(-action.oxygenCost);
    }
    if (crisis.oxygenPenalty > 0) {
      result.oxygenLoss += crisis.oxygenPenalty;
      GameState.modifyOxygen(-crisis.oxygenPenalty);
    }

    // ---- Consume supply cost ----
    const supplyOutcome = consumeActionSupply(action, 1, { allowClutch: true });
    if (supplyOutcome && supplyOutcome.clutchSaved) {
      result.clutchSaved = true;
    }

    // ---- Injury check (standard, outside of gamble) ----
    if (!action.gamble || !result.crewInjured) {
      // Only roll if gamble didn't already injure someone
      // Trust >= 7: crew coordination reduces injury chance by 40%
      let adjustedInjuryChance = action.injuryChance;
      const trustLevel = GameState.getTrack('trust');
      if (trustLevel >= 7) {
        adjustedInjuryChance = adjustedInjuryChance * 0.6;
      }
      if (action.roleRequired) {
        const rel = GameState.getRelationship(action.roleRequired);
        if (rel >= 8) adjustedInjuryChance *= 0.8;
        else if (rel <= 3) adjustedInjuryChance *= 1.2;
      }
      if (adjustedInjuryChance > 0 && action.roleRequired && Math.random() * 100 < adjustedInjuryChance) {
        const injured = GameState.injureCrew(action.roleRequired);
        if (injured) {
          result.crewInjured = action.roleRequired;
          result.message += ` ${s.crew[action.roleRequired].name} was injured during the operation.`;
        }
      }
    }

    // ---- Apply track nudges ----
    if (action.trackNudge) {
      applyTrackNudge(action.trackNudge);
    }

    if (actionIndex > 0) {
      GameState.setFlag('crisis_imperfect_choice', true);
    }

    // ---- Apply consequence systems (flags, zones, scheduled crises, crew locks) ----
    applyActionConsequences(crisis, action, result);
    maybeApplyJackpotOutcome(action, result);

    return result;
  }

  // ---- Helper: apply track nudges ----
  function applyTrackNudge(nudge) {
    if (!nudge) return;
    if (nudge.trust) GameState.modifyTrack('trust', nudge.trust);
    if (nudge.drill) GameState.modifyTrack('drill', nudge.drill);
    if (nudge.signal) GameState.modifyTrack('signal', nudge.signal);
  }

  function maybeApplyJackpotOutcome(action, result) {
    if (!action || !Array.isArray(action.jackpotOutcomes) || action.jackpotOutcomes.length === 0) return;
    if (action.gamble && result.gambleSuccess === false) return;

    const outcome = action.jackpotOutcomes.find(entry => {
      const chance = typeof entry.chance === 'number' ? entry.chance : 0;
      return Math.random() * 100 < chance;
    });
    if (!outcome) return;

    const effects = outcome.effects || {};
    if (typeof effects.hull === 'number') GameState.modifyHull(effects.hull);
    if (typeof effects.power === 'number') GameState.modifyPower(effects.power);
    if (typeof effects.oxygen === 'number') GameState.modifyOxygen(effects.oxygen);
    if (typeof effects.repairKits === 'number') {
      GameState.get().repairKits = Math.max(0, GameState.get().repairKits + effects.repairKits);
    }
    if (typeof effects.medPacks === 'number') {
      GameState.get().medPacks = Math.max(0, GameState.get().medPacks + effects.medPacks);
    }
    if (typeof effects.oxygenCanisters === 'number') {
      GameState.get().oxygenCanisters = Math.max(0, GameState.get().oxygenCanisters + effects.oxygenCanisters);
    }
    if (typeof effects.mutinyRisk === 'number') GameState.modifyMutinyRisk(effects.mutinyRisk);
    if (effects.track) applyTrackNudge(effects.track);
    if (Array.isArray(effects.flags)) {
      effects.flags.forEach(flag => GameState.setFlag(flag, true));
    }

    if (effects.schedule && effects.schedule.crisisTypeId) {
      GameState.scheduleCrisis(
        effects.schedule.crisisTypeId,
        typeof effects.schedule.stagesFromNow === 'number' ? effects.schedule.stagesFromNow : 1,
        effects.schedule.severity || null,
        'jackpot',
        effects.schedule.description || null
      );
    }

    result.jackpot = {
      label: outcome.label || 'Jackpot',
      message: outcome.message || 'High-variance strategy produced a major upside.'
    };
    result.message += ` ${result.jackpot.message}`;
    GameState.addLogEntry(result.jackpot.message, 'success');
  }

  function resolveGateFailure(crisis, action, gateMode = 'hold') {
    const s = GameState.get();
    const result = {
      success: false,
      resolved: false,
      message: '',
      hullDamage: 0,
      powerDrain: 0,
      oxygenLoss: 0,
      crewInjured: null,
      crewKilled: null,
      gateMode,
      gateFailed: true
    };

    const halfHull = Math.ceil((action.hullCost || 0) * 0.5);
    const halfPower = Math.ceil((action.powerCost || 0) * 0.5);
    const halfOxygen = Math.ceil((action.oxygenCost || 0) * 0.5);

    if (halfHull > 0) {
      GameState.modifyHull(-halfHull, 'gate_fumble');
      result.hullDamage += halfHull;
    }
    if (halfPower > 0) {
      GameState.modifyPower(-halfPower, 'gate_fumble');
      result.powerDrain += halfPower;
    }
    if (halfOxygen > 0) {
      GameState.modifyOxygen(-halfOxygen, 'gate_fumble');
      result.oxygenLoss += halfOxygen;
    }

    consumeActionSupply(action, 0.5, { allowClutch: false });

    if (gateMode === 'key_sequence') {
      Object.keys(s.crew || {}).forEach(role => {
        const crew = s.crew[role];
        if (!crew || crew.status === 'dead') return;
        crew.health = Math.max(0, crew.health - 5);
        if (crew.health === 0) {
          GameState.killCrew(role);
          result.crewKilled = role;
        } else if (crew.status !== 'dead') {
          crew.status = crew.health <= 30 ? 'critical' : (crew.health <= 70 ? 'injured' : crew.status);
        }
      });
      result.message = 'System Backfire: decryption failed. Crew neural feedback spike detected.';
    } else if (gateMode === 'grid_calibration') {
      result.message = 'Calibration fumbled. Vent sequence failed to lock.';
    } else {
      result.message = 'Fumble: action released before lock-in. Partial costs consumed.';
    }

    return result;
  }

  // ---- Helper: consume action supply costs ----
  function consumeActionSupply(action, factor = 1, options = {}) {
    const allowClutch = options.allowClutch !== false;
    const cost = action.supplyCost;
    if (!cost || !cost.type) return;

    const hasSupplyCost = !!(cost.type || cost.type2);
    if (allowClutch && hasSupplyCost && action.roleRequired && GameState.getRelationship(action.roleRequired) > 8 && Math.random() < 0.15) {
      const crewName = GameState.get().crew[action.roleRequired] ? GameState.get().crew[action.roleRequired].name : 'CREW';
      GameState.addLogEntry(`[${crewName}] pulled a miracle. Resource saved.`, 'success');
      return { clutchSaved: true };
    }

    const amountFromCost = (val) => {
      if (typeof val === 'string' && val === 'all') return 'all';
      const numeric = typeof val === 'number' ? val : 1;
      const scaled = Math.ceil(Math.max(0, numeric) * Math.max(0, factor));
      return Math.max(0, scaled);
    };

    // Handle 'all' amount (e.g. use all remaining medPacks)
    if (cost.amount === 'all') {
      const s = GameState.get();
      const halfFactor = Math.max(0, Math.min(1, factor));
      switch (cost.type) {
        case 'repairKit':
          {
            const n = Math.ceil(s.repairKits * halfFactor);
            for (let i = 0; i < n; i++) GameState.useRepairKit();
          }
          break;
        case 'medPack':
          {
            const n = Math.ceil(s.medPacks * halfFactor);
            for (let i = 0; i < n; i++) GameState.useMedPack();
          }
          break;
        case 'oxygenCanister':
          {
            const n = Math.ceil(s.oxygenCanisters * halfFactor);
            for (let i = 0; i < n; i++) GameState.useOxygenCanister();
          }
          break;
      }
    } else {
      // Consume specified amount
      const amount = amountFromCost(cost.amount);
      for (let i = 0; i < amount; i++) {
        switch (cost.type) {
          case 'repairKit': GameState.useRepairKit(); break;
          case 'medPack': GameState.useMedPack(); break;
          case 'oxygenCanister': GameState.useOxygenCanister(); break;
          case 'power': GameState.modifyPower(-amount, 'supply_cost'); return { clutchSaved: false }; // power is a flat amount
        }
      }
    }

    // Handle dual supply cost (type2/amount2)
    if (cost.type2) {
      const amount2 = amountFromCost(cost.amount2);
      for (let i = 0; i < amount2; i++) {
        switch (cost.type2) {
          case 'repairKit': GameState.useRepairKit(); break;
          case 'medPack': GameState.useMedPack(); break;
          case 'oxygenCanister': GameState.useOxygenCanister(); break;
        }
      }
    }

    return { clutchSaved: false };
  }

  function applyActionConsequences(crisis, action, result) {
    const crisisId = crisis.type.id || crisis.type;

    // Flag that this crisis type was encountered
    GameState.setFlag('encountered_' + crisisId, (GameState.getFlag('encountered_' + crisisId) || 0) + 1);

    if (typeof action.mutinyRiskDelta === 'number') {
      GameState.modifyMutinyRisk(action.mutinyRiskDelta);
    }

    // ---- Template-driven flags ----
    if (action.setFlags && Array.isArray(action.setFlags)) {
      for (const flag of action.setFlags) {
        GameState.setFlag(flag, true);
        // Log a warning for significant flags
        const flagWarnings = {
          'comms_reboot_gap': 'Comms reboot left a monitoring gap. Next crisis timer reduced.',
          'surface_abandoned': 'Surface contact permanently severed. The crew is alone now.',
          'anchor_deployed': 'Emergency anchor deployed. Station mobility permanently lost.',
          'reactor_heat_vented': 'Radiation levels elevated in Engine Bay corridor.',
          'toxins_vented': 'Toxins vented alongside O2. Air quality degraded station-wide.',
          'coolant_crosslinked': 'Coolant cross-linked from non-critical systems. Future leaks will cascade.',
          'air_vents_sealed': 'Air vents sealed. Circulation restricted across multiple zones.',
          'pathogen_exposure': 'Pathogen partially released during quarantine. Latent risk remains.',
          'pathogen_studied': 'Pathogen samples collected for study. Medically useful — but exposure risk increased.',
          'sedative_used': 'Sedatives administered. Crew morale is fragile.',
          'compartment_locked': 'Compartment locked down. Crew trust fractured further.',
          'organism_studied': 'Organism samples collected. The specimens are changing.',
          'zones_evacuated': 'Adjacent zones evacuated. Organism has more room to spread.',
          'emergency_o2_used': 'Emergency O2 deployed. Recycler issue remains unresolved.',
          'zones_sealed': 'Non-essential zones sealed. Movement severely limited.',
          'drill_bay_abandoned': 'Drill Bay abandoned. Geological survey capability lost.',
          'signal_embraced': 'The signal was embraced. It is louder now.',
          'degraded_comms': 'Signal interference degraded comms reliability.',
          'low_power_mode': 'Station running in low-power mode to conserve reserves.',
          'mutiny_whispers': 'Crew side-channel traffic detected in internal comm logs.',
          'mutiny_lockout_attempt': 'Unauthorized command-bus lockout probes detected.',
          'mutiny_full_break': 'Crew command fracture escalated to open mutiny posture.',
          'mutiny_shared_control': 'Shared-control charter active. Some orders may be countermanded.',
          'impostor_ignored': 'Anomaly dismissed. Background risk profile increased.'
        };
        if (flagWarnings[flag]) {
          GameState.addLogEntry('WARNING: ' + flagWarnings[flag], 'warning');
        }
      }
    }

    // ---- Template-driven zone compromise ----
    if (action.compromiseZone && action.compromiseZone.zone) {
      GameState.compromiseZone(
        action.compromiseZone.zone,
        action.compromiseZone.source || crisisId,
        action.compromiseZone.level || 1
      );
      GameState.addLogEntry(`ZONE STATUS: ${action.compromiseZone.zone} is now COMPROMISED.`, 'warning');
    }

    // ---- Template-driven scheduled crisis ----
    if (action.scheduleCrisis) {
      const sc = action.scheduleCrisis;
      GameState.scheduleCrisis(
        sc.crisisTypeId,
        sc.stagesFromNow,
        sc.severity || null,
        crisisId,
        sc.description || null
      );
      // Don't log this — it should be a surprise
    }

    // ---- Template-driven delayed echo ----
    if (action.delayedEcho) {
      GameState.queueDelayedEcho(action.delayedEcho, crisisId);
    }

    // ---- Template-driven crew lock ----
    if (action.lockCrew) {
      const lc = action.lockCrew;
      GameState.lockCrew(lc.role, lc.turns, lc.reason);
      const crewName = GameState.get().crew[lc.role] ? GameState.get().crew[lc.role].name : lc.role;
      GameState.addLogEntry(`${crewName} is now locked: ${lc.reason} (${lc.turns} crises).`, 'system');
    }

    // ---- Track desperate measures flag for narrative use ----
    // Any action with high hull cost or injury chance counts as desperate
    if ((action.hullCost >= 10) || (action.injuryChance >= 20)) {
      GameState.setFlag('desperate_measures', (GameState.getFlag('desperate_measures') || 0) + 1);
    }

    applyRolePhilosophyResponse(action, result);
    applyMutinyDriftFromAction(action);
    maybeSeedImpostorFromAction(action);
    processIdentityOutcome(crisis, action, result);
  }

  function applyRolePhilosophyResponse(action, result) {
    if (!action) return;
    const t = action.trackNudge || {};

    // Role used and not injured generally improves rapport.
    if (action.roleRequired && !result.crewInjured && !result.crewKilled) {
      GameState.modifyRelationship(action.roleRequired, 1);
    } else if (action.roleRequired && (result.crewInjured || result.crewKilled)) {
      GameState.modifyRelationship(action.roleRequired, -2);
    }

    // Okafor values life-first choices, dislikes ruthless trust-negative calls.
    if (t.trust > 0) GameState.modifyRelationship('medic', 1);
    if (t.trust < 0) GameState.modifyRelationship('medic', -1);

    // Vasquez favors decisive action under pressure.
    if ((action.label || '').match(/force|lockdown|intervention|counter-hack|martial/i)) {
      GameState.modifyRelationship('security', 1);
    }

    // Chen aligns with mission throughput but dislikes abandoning infrastructure.
    if (t.drill > 0) GameState.modifyRelationship('engineer', 1);
    if ((action.label || '').match(/abandon|evacuate and vent|seal non-essential zones/i)) {
      GameState.modifyRelationship('engineer', -1);
    }

    // Kimura leans into signal-facing approaches.
    if (t.signal > 0) GameState.modifyRelationship('systems', 1);
    if ((action.label || '').match(/isolation protocol|ignore anomaly/i)) {
      GameState.modifyRelationship('systems', -1);
    }
  }

  function applyMutinyDriftFromAction(action) {
    const trust = GameState.getTrack('trust');
    const t = action.trackNudge || {};
    const harshFlagNames = ['surface_abandoned', 'compartment_locked', 'zones_sealed', 'mutiny_brutal_suppression', 'drill_bay_abandoned'];
    const harsh = (action.setFlags || []).some(flag => harshFlagNames.includes(flag));

    if (trust <= 3 && harsh) {
      GameState.modifyMutinyRisk(2);
      GameState.setFlag('mutiny_whispers', true);
    }
    if (t.trust < 0) {
      GameState.modifyMutinyRisk(Math.abs(t.trust));
    } else if (t.trust > 0 && trust >= 6) {
      GameState.modifyMutinyRisk(-1);
    }

    const mr = GameState.getMutinyRisk();
    if (mr >= 4) GameState.setFlag('mutiny_whispers', true);
    if (mr >= 6) GameState.setFlag('mutiny_lockout_attempt', true);
    if (mr >= 8) GameState.setFlag('mutiny_full_break', true);
  }

  function maybeSeedImpostorFromAction(action) {
    if (GameState.getInfectedRole()) return;
    const flags = action.setFlags || [];
    const signalTrack = GameState.getTrack('signal');

    let chance = 0;
    if (flags.includes('pathogen_studied') || flags.includes('organism_studied')) chance = Math.max(chance, 0.3);
    if (flags.includes('signal_embraced')) chance = Math.max(chance, 0.25);
    if ((action.trackNudge && action.trackNudge.signal >= 2) || signalTrack >= 8) chance = Math.max(chance, 0.14);

    if (chance > 0) {
      const role = GameState.maybeAssignInfectedRole(chance);
      if (role) {
        GameState.setFlag('impostor_seeded', true);
        GameState.addLogEntry('ANOMALY: biometric baseline drift detected in crew telemetry.', 'warning');
      }
    }
  }

  function pickRandomAliveRole(excludingRole = null) {
    const s = GameState.get();
    const roles = Object.keys(s.crew).filter(role => s.crew[role].status !== 'dead' && role !== excludingRole);
    if (roles.length === 0) return null;
    return roles[Math.floor(Math.random() * roles.length)];
  }

  function processIdentityOutcome(crisis, action, result) {
    const crisisId = crisis.type.id || crisis.type;
    const identityChoice = action.identityChoice;
    if (!identityChoice) return;

    const s = GameState.get();
    const infectedRole = GameState.getInfectedRole();
    const infectedAlive = infectedRole && s.crew[infectedRole] && s.crew[infectedRole].status !== 'dead';

    if (crisisId === 'identity_breach_detected') {
      GameState.revealInfectedRole();

      if (identityChoice === 'purge') {
        // Base suspicion is imperfect; stronger if anomalies are obvious.
        const accuracy = GameState.getTrack('signal') >= 8 ? 0.75 : 0.62;
        let targetRole = pickRandomAliveRole();
        let correct = false;
        if (infectedAlive && Math.random() < accuracy) {
          targetRole = infectedRole;
          correct = true;
        } else if (infectedAlive && targetRole === infectedRole) {
          // Avoid accidental perfect certainty outside the accuracy roll.
          targetRole = pickRandomAliveRole(infectedRole) || targetRole;
        }

        if (targetRole) {
          GameState.killCrew(targetRole);
        }

        if (correct && targetRole === infectedRole) {
          GameState.setFlag('impostor_purged_correctly', true);
          GameState.setFlag('impostor_arc_resolved', true);
          GameState.clearInfectedRole();
          GameState.modifyTrack('signal', -1);
          result.message += ` Target confirmed: ${GameState.CREW_ROLES[targetRole].fullName}. Compromise ended.`;
        } else {
          GameState.setFlag('impostor_wrong_purge', true);
          GameState.setFlag('impostor_survived', true);
          GameState.modifyTrack('trust', -2);
          GameState.modifyMutinyRisk(2);
          if (targetRole) {
            result.message += ` ${GameState.CREW_ROLES[targetRole].fullName} was innocent. The real compromise remains.`;
          } else {
            result.message += ' Purge order executed with no confirmed host. Uncertainty deepens.';
          }
        }
      } else if (identityChoice === 'quarantine') {
        GameState.setFlag('impostor_quarantine_pending', true);
        result.message += ' Quarantine verdict scheduled for next phase.';
      } else if (identityChoice === 'ignore') {
        GameState.setFlag('impostor_ignored', true);
        GameState.modifyMutinyRisk(1);
      }
      return;
    }

    if (crisisId === 'quarantine_verification') {
      const confirmed = !!infectedAlive;
      GameState.setFlag('impostor_quarantine_pending', false);

      if (identityChoice === 'purge_confirmed') {
        if (confirmed && infectedRole) {
          GameState.killCrew(infectedRole);
          GameState.clearInfectedRole();
          GameState.setFlag('impostor_purged_correctly', true);
          GameState.setFlag('impostor_arc_resolved', true);
          result.message += ` Verification confirmed compromise. ${GameState.CREW_ROLES[infectedRole].fullName} was purged.`;
        } else {
          const innocent = pickRandomAliveRole();
          if (innocent) GameState.killCrew(innocent);
          GameState.setFlag('impostor_wrong_purge', true);
          GameState.modifyTrack('trust', -2);
          GameState.modifyMutinyRisk(2);
          result.message += ' Verification was false-positive. Innocent crew were lost.';
        }
      } else if (identityChoice === 'release') {
        if (confirmed) {
          GameState.setFlag('impostor_survived', true);
          GameState.scheduleCrisis('impostor_sabotage', 0, 'Cascading', 'quarantine_release', 'Released subject triggered immediate sabotage.');
          GameState.modifyTrack('trust', -1);
          result.message += ' Release order was exploited. Sabotage signatures detected.';
        } else {
          GameState.setFlag('impostor_false_alarm_cleared', true);
          GameState.modifyTrack('trust', 2);
          result.message += ' Quarantine cleared. Innocence verified. Trust partially restored.';
        }
      } else if (identityChoice === 'delay') {
        GameState.setFlag('impostor_survived', true);
        if (confirmed) {
          GameState.scheduleCrisis('impostor_sabotage', 0, 'Critical', 'quarantine_delay', 'Delay allowed compromised crew to trigger sabotage.');
        }
        GameState.modifyMutinyRisk(1);
      }
      return;
    }

    if (crisisId === 'impostor_sabotage' && identityChoice === 'trace') {
      if (infectedAlive && Math.random() < 0.55) {
        GameState.setFlag('impostor_trace_lock', true);
        GameState.scheduleCrisis('identity_breach_detected', 0, 'Critical', 'trace_lock', 'Trace lock isolated one compromised identity.');
        result.message += ' Trace lock isolated a likely host signature.';
      } else {
        result.message += ' Trace failed to isolate a unique host signature.';
      }
    }
  }

  function resolveCrisisTimeout(crisis) {
    const s = GameState.get();
    const result = {
      message: crisis.flavourFail,
      hullDamage: crisis.hullDamage,
      powerDrain: crisis.powerDrain,
      oxygenLoss: 0,
      crewInjured: null,
      crewKilled: null
    };

    // Full damage on timeout
    GameState.modifyHull(-crisis.hullDamage);
    GameState.modifyPower(-crisis.powerDrain);

    // Oxygen loss on life support crises
    if (crisis.zone === 'Life Support') {
      result.oxygenLoss = 15;
      GameState.modifyOxygen(-15);
    }
    if (crisis.oxygenPenalty > 0) {
      result.oxygenLoss += crisis.oxygenPenalty;
      GameState.modifyOxygen(-crisis.oxygenPenalty);
    }

    // Injury/death risk on timeout — higher than action resolution
    // Trust >= 7: reduces timeout injury/death chances by 30%
    const trustTrack = GameState.getTrack('trust');
    const trustReduction = trustTrack >= 7 ? 0.7 : 1.0;
    if (crisis.requiredRole) {
      const crew = s.crew[crisis.requiredRole];
      const rel = GameState.getRelationship(crisis.requiredRole);
      const relFactor = rel >= 8 ? 0.85 : (rel <= 3 ? 1.2 : 1.0);
      if (crew && crew.status === 'active') {
        if (crisis.severity === 'Critical' || crisis.severity === 'Cascading') {
          // Critical/Cascading timeout can kill
          if (Math.random() < 0.3 * trustReduction * relFactor) {
            GameState.killCrew(crisis.requiredRole);
            result.crewKilled = crisis.requiredRole;
            result.message += ` ${crew.name} did not survive.`;
          } else if (Math.random() < 0.6 * trustReduction * relFactor) {
            GameState.injureCrew(crisis.requiredRole);
            result.crewInjured = crisis.requiredRole;
            result.message += ` ${crew.name} was critically injured.`;
          }
        } else {
          // Minor/Serious timeout — injury only
          if (Math.random() < (crisis.injuryRisk / 100) * trustReduction * relFactor) {
            GameState.injureCrew(crisis.requiredRole);
            result.crewInjured = crisis.requiredRole;
            result.message += ` ${crew.name} was injured.`;
          }
        }
      }
    }

    return result;
  }

  // consumeResource is no longer used — supply consumption is handled per-action
  // in consumeActionSupply() called from resolveAction().
  // Kept as a no-op stub in case any external code still calls it.
  function consumeResource(crisis) {
    // DEPRECATED: No-op. Supply costs are now per-action via consumeActionSupply().
  }

  // ---- Secret Scenario Generation ----

  function getSecretScenario(id) {
    return SECRET_SCENARIOS[id] || null;
  }

  function activateUnresponsive() {
    const s = GameState.get();
    s.unresponsiveActive = true;
  }

  function getStoryScenarioForStage(stage) {
    const scenarioId = Object.keys(STORY_SCENARIOS).find(id => {
      const scenario = STORY_SCENARIOS[id];
      return scenario.stage === stage && !GameState.hasFlag(scenario.onceFlag);
    });
    if (!scenarioId) return null;
    return { id: scenarioId, ...STORY_SCENARIOS[scenarioId] };
  }

  function resolveStoryScenarioChoice(scenarioId, choiceIndex) {
    const scenario = STORY_SCENARIOS[scenarioId];
    if (!scenario) {
      return { success: false, message: 'Story directive missing.' };
    }

    const clampedIndex = Math.max(0, Math.min(choiceIndex, scenario.choices.length - 1));
    const choice = scenario.choices[clampedIndex];
    GameState.setFlag(scenario.onceFlag, true);

    applyStoryEffects(choice.effects || {}, scenarioId);
    return {
      success: true,
      message: choice.outcomeText || 'Directive logged.',
      choiceLabel: choice.label,
      effects: choice.effects || {}
    };
  }

  function resolveSignalFromBelow(investigate) {
    const s = GameState.get();
    s.signalFromBelowTriggered = true;

    if (investigate) {
      // Risk: trigger unknown crisis
      const unknownCrisis = {
        id: 'signal_unknown_' + Date.now(),
        type: {
          id: 'unknown_signal',
          zone: 'Drill Bay',
          name: '???  UNKNOWN ORIGIN',
          description: 'Something is responding to the drill. The station shudders. This was not in any manual.',
          requiredRole: 'engineer',
          flavourResolve: 'The signal stopped. The station stabilises. But something has changed.',
          flavourFail: 'The signal intensifies. The hull screams. Whatever is down there — it knows we are here.'
        },
        severity: 'Critical',
        zone: 'Drill Bay',
        name: '??? UNKNOWN ORIGIN',
        description: 'Something is responding to the drill. The station shudders. This was not in any manual.',
        requiredRole: 'engineer',
        timeLimit: 25,
        hullDamage: 25,
        powerDrain: 15,
        injuryRisk: 50,
        actionLockCount: 0, // "Embrace the Signal" is pre-locked; no additional locks needed
        complication: { id: 'signal_anomaly', text: 'Signal source is not geological. Not biological. Unknown.', effect: () => {} },
        actions: [
          {
            index: 0, label: 'Reinforce Hull Plating',
            sublabel: 'Stabilise the hull. Uses repair kit. Signal +1.',
            roleRequired: 'engineer', roleName: 'Engineer',
            hullCost: 0, powerCost: 0, oxygenCost: 0,
            supplyCost: { type: 'repairKit', amount: 1 },
            injuryChance: 10,
            trackNudge: { trust: 0, drill: 0, signal: 1 },
            resolveText: 'Hull plating reinforced. The signal stopped. The station stabilises. But something has changed.',
            available: s.crew.engineer.status === 'active', locked: false, key: '1'
          },
          {
            index: 1, label: 'Reverse Drill Direction',
            sublabel: 'Pull back from the source. Drill -2, Trust +1.',
            roleRequired: 'systems', roleName: 'Systems Officer',
            hullCost: 5, powerCost: 10, oxygenCost: 0,
            supplyCost: null,
            injuryChance: 5,
            trackNudge: { trust: 1, drill: -2, signal: 0 },
            resolveText: 'Drill reversed. We are pulling away from whatever that was. The crew breathes easier.',
            available: s.crew.systems.status === 'active', locked: false, key: '2'
          },
          {
            index: 2, label: 'Emergency Ascent Prep',
            sublabel: 'Prepare to flee. -15 power. Trust +1.',
            roleRequired: null, roleName: null,
            hullCost: 0, powerCost: 15, oxygenCost: 0,
            supplyCost: null,
            injuryChance: 0,
            trackNudge: { trust: 1, drill: -1, signal: 0 },
            resolveText: 'Ascent systems primed. The station lurches upward. Whatever is down there — we are leaving it behind.',
            available: true, locked: false, key: '3'
          },
          {
            index: 3, label: 'Embrace the Signal',
            sublabel: 'Open all channels. Signal +3. Unknown consequences.',
            roleRequired: 'security', roleName: 'Security Officer',
            hullCost: 0, powerCost: 0, oxygenCost: 0,
            supplyCost: null,
            injuryChance: 15,
            trackNudge: { trust: -1, drill: 1, signal: 3 },
            resolveText: 'All channels opened. The signal flooded the station. Every screen flickered. Something changed.',
            setFlags: ['signal_embraced'],
            available: s.crew.security.status === 'active', locked: true, key: '4'
          }
        ],
        flavourResolve: 'The signal stopped. The station stabilises. But something has changed.',
        flavourFail: 'The signal intensifies. The hull screams. Whatever is down there — it knows we are here.',
        resolved: false
      };
      return { crisis: unknownCrisis, reward: true };
    }

    return { crisis: null, reward: false };
  }

  // ---- Random Crew Upgrade ----

  function getRandomCrewUpgrade() {
    const s = GameState.get();
    const available = CREW_UPGRADES.filter(u => {
      return s.crew[u.role] && s.crew[u.role].status !== 'dead' && !GameState.crewHasUpgrade(u.role, u.id);
    });
    if (available.length === 0) return null;
    const upgrade = available[Math.floor(Math.random() * available.length)];
    GameState.addCrewUpgrade(upgrade.role, upgrade);
    return upgrade;
  }

  // ---- Utility ----

  function weightedRandom(items) {
    const total = items.reduce((sum, item) => sum + item.weight, 0);
    let roll = Math.random() * total;
    for (const item of items) {
      roll -= item.weight;
      if (roll <= 0) return item.type;
    }
    return items[items.length - 1].type;
  }

  function shuffleActions(actions) {
    const arr = actions.slice();
    for (let i = arr.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [arr[i], arr[j]] = [arr[j], arr[i]];
    }
    return arr;
  }

  function applyStoryEffects(effects, source = 'story') {
    if (!effects) return;

    if (effects.track) {
      if (effects.track.trust) GameState.modifyTrack('trust', effects.track.trust);
      if (effects.track.drill) GameState.modifyTrack('drill', effects.track.drill);
      if (effects.track.signal) GameState.modifyTrack('signal', effects.track.signal);
    }

    if (Array.isArray(effects.flags)) {
      effects.flags.forEach(flag => GameState.setFlag(flag, true));
    }

    if (Array.isArray(effects.schedule)) {
      effects.schedule.forEach(sc => {
        if (!sc || !sc.crisisTypeId) return;
        GameState.scheduleCrisis(
          sc.crisisTypeId,
          typeof sc.stagesFromNow === 'number' ? sc.stagesFromNow : 1,
          sc.severity || null,
          source,
          sc.description || null
        );
      });
    }

    if (effects.delayedEcho) {
      GameState.queueDelayedEcho(effects.delayedEcho, source);
    }
    if (Array.isArray(effects.delayedEchoes)) {
      effects.delayedEchoes.forEach(echo => {
        if (echo) GameState.queueDelayedEcho(echo, source);
      });
    }

    if (effects.activateUnresponsive) {
      activateUnresponsive();
    }
  }

  // ---- AI Director Layer ----

  function clamp(n, min, max) {
    return Math.max(min, Math.min(max, n));
  }

  function makeDirectorNode(node, idx = 0) {
    if (!node || typeof node !== 'object') return null;
    const type = DIRECTOR_NODE_TYPES.includes(String(node.type || '').toLowerCase())
      ? String(node.type).toLowerCase()
      : 'hazard';
    const risk = DIRECTOR_RISKS.includes(String(node.risk || '').toLowerCase())
      ? String(node.risk).toLowerCase()
      : 'medium';
    return {
      id: String(node.id || `node_${idx + 1}`),
      name: String(node.name || `Route ${idx + 1}`),
      type,
      risk
    };
  }

  function getFallbackMapNodes(stage = 1, hull = 100) {
    const s = clamp(Number(stage || 1), 1, 99);
    const h = clamp(Number(hull || 100), 0, 100);
    const nodes = [];

    const supplyNodes = [
      { name: 'Emergency Cache', type: 'supply', risk: 'low' },
      { name: 'Life Support Depot', type: 'supply', risk: 'medium' },
      { name: 'Cold Storage Annex', type: 'supply', risk: 'low' }
    ];
    const hazardNodes = [
      { name: 'Thermal Vents', type: 'hazard', risk: 'high' },
      { name: 'Shear Corridor', type: 'hazard', risk: 'medium' },
      { name: 'Faulted Bulkhead', type: 'hazard', risk: 'high' }
    ];
    const anomalyNodes = [
      { name: 'Signal Bloom', type: 'anomaly', risk: 'medium' },
      { name: 'Echo Channel', type: 'anomaly', risk: 'high' },
      { name: 'Drift Relay', type: 'anomaly', risk: 'medium' }
    ];
    const bossNodes = [
      { name: 'The Leviathan', type: 'boss', risk: 'high' },
      { name: 'Channel Zero Core', type: 'boss', risk: 'high' }
    ];

    const pick = (arr) => ({ ...arr[Math.floor(Math.random() * arr.length)] });

    if (h < 30) {
      nodes.push(pick(supplyNodes));
    } else {
      nodes.push(pick(hazardNodes));
    }
    nodes.push(pick(anomalyNodes));
    if (s > 3 && Math.random() < 0.55) {
      nodes.push(pick(bossNodes));
    } else {
      nodes.push(h < 30 ? pick(supplyNodes) : pick(hazardNodes));
    }

    return nodes.map((node, idx) => ({ ...node, id: `node_${idx + 1}` }));
  }

  function normalizeMapNodes(nodes, stage = 1, hull = 100) {
    const input = Array.isArray(nodes) ? nodes : [];
    const normalized = input.map((node, idx) => makeDirectorNode(node, idx)).filter(Boolean).slice(0, 3);
    const fallback = getFallbackMapNodes(stage, hull);

    const markKey = (node) => `${String(node.id)}|${String(node.name).toLowerCase()}|${String(node.type)}`;
    const used = new Set();
    const consumeFallback = () => {
      for (const candidate of fallback) {
        const key = markKey(candidate);
        if (!used.has(key)) return { ...candidate };
      }
      return {
        id: `node_${Math.floor(Math.random() * 9000) + 1000}`,
        name: `Route ${Math.floor(Math.random() * 90) + 10}`,
        type: 'hazard',
        risk: 'medium'
      };
    };

    for (let i = 0; i < normalized.length; i++) {
      const key = markKey(normalized[i]);
      if (used.has(key)) {
        normalized[i] = consumeFallback();
      }
      used.add(markKey(normalized[i]));
    }

    while (normalized.length < 3) {
      const idx = normalized.length;
      normalized.push({ ...fallback[idx], id: `node_${idx + 1}` });
    }

    const distinctTypes = new Set(normalized.map(node => node.type));
    if (distinctTypes.size < 2 && normalized[2]) {
      const replacement = fallback.find(node => node.type !== normalized[0].type) || { name: 'Signal Bloom', type: 'anomaly', risk: 'medium' };
      normalized[2] = { ...replacement, id: normalized[2].id };
    }

    if (hull < 30 && !normalized.some(node => node.type === 'supply')) {
      normalized[2] = { ...fallback.find(node => node.type === 'supply') || fallback[2], id: normalized[2].id };
    }
    if (stage > 3 && !normalized.some(node => node.type === 'boss') && Math.random() < 0.4) {
      normalized[1] = { id: normalized[1].id, name: 'The Leviathan', type: 'boss', risk: 'high' };
    }
    return normalized;
  }

  function getCrisisTypeIdSet() {
    return new Set(CRISIS_TYPES.map(type => type.id));
  }

  function getFallbackDirectedCrisis(gameState = {}, node = null) {
    const stage = clamp(Number(gameState.stage || 1), 1, 99);
    const hull = clamp(Number(gameState.hull || 100), 0, 100);
    const power = clamp(Number(gameState.power || 100), 0, 100);
    const oxygen = clamp(Number(gameState.oxygen || 100), 0, 100);
    const minResource = Math.min(hull, power, oxygen);
    const highResources = minResource >= 65;
    const desperate = minResource < 30;
    const nodeType = node && typeof node.type === 'string' ? node.type.toLowerCase() : 'hazard';

    let typePool = ['navigation_failure', 'comms_blackout', 'coolant_leak', 'oxygen_failure'];
    if (nodeType === 'hazard') typePool = ['pressure_rupture', 'reactor_overload', 'coolant_leak'];
    if (nodeType === 'anomaly') typePool = ['signal_jamming', 'comms_blackout', 'identity_breach_detected'];
    if (nodeType === 'supply') typePool = ['oxygen_failure', 'navigation_failure', 'crew_breakdown'];
    if (nodeType === 'boss') typePool = ['pressure_rupture', 'reactor_overload', 'command_lockout_attempt'];

    const typeId = typePool[Math.floor(Math.random() * typePool.length)];
    const severity = desperate
      ? (Math.random() < 0.5 ? 'Serious' : 'Critical')
      : (highResources ? (Math.random() < 0.5 ? 'Critical' : 'Cascading') : (stage >= 4 ? 'Critical' : 'Serious'));

    const riskProfile = desperate ? 'desperate_bargain' : (highResources ? 'high_risk_high_reward' : 'balanced');
    const routeName = node && node.name ? String(node.name) : 'selected route';
    const opener = desperate
      ? `Desperate bargain at ${routeName}: one system can be stabilized only by straining another.`
      : `Route lock from ${routeName}: director predicts a ${severity.toLowerCase()} incident with volatile upside.`;
    const success = desperate
      ? 'You paid a steep price, but the bargain held. The station remains operational.'
      : 'Risk converted to momentum. Systems stabilized with stronger than expected recovery.';
    const failure = desperate
      ? 'The bargain failed. Reserve margins collapsed and the station slipped into cascading loss.'
      : 'The high-risk directive backfired. Secondary failures are now propagating.';

    return { typeId, severity, opener, success, failure, riskProfile };
  }

  function isDirectedCrisisPayload(payload) {
    if (!payload || typeof payload !== 'object') return false;
    const typeSet = getCrisisTypeIdSet();
    if (!typeSet.has(String(payload.typeId))) return false;
    if (!GameState.SEVERITY_LEVELS.includes(String(payload.severity))) return false;
    if (typeof payload.opener !== 'string' || !payload.opener.trim()) return false;
    if (typeof payload.success !== 'string' || !payload.success.trim()) return false;
    if (typeof payload.failure !== 'string' || !payload.failure.trim()) return false;
    return true;
  }

  function buildDirectedCrisis(payload, localRecent = []) {
    if (!isDirectedCrisisPayload(payload)) return null;
    const crisis = generateCrisis(
      String(payload.typeId),
      String(payload.severity),
      String(payload.opener),
      localRecent
    );
    crisis.flavourResolve = String(payload.success);
    crisis.flavourFail = String(payload.failure);
    crisis.directed = true;
    crisis.directorRiskProfile = payload.riskProfile ? String(payload.riskProfile) : 'balanced';
    return crisis;
  }

  function buildFallbackDialogueLines(dialogue = {}) {
    const kind = dialogue && typeof dialogue.kind === 'string' ? dialogue.kind.toLowerCase() : 'downtime';
    const role = dialogue && typeof dialogue.role === 'string' ? dialogue.role.toLowerCase() : '';
    const roleName = role && GameState.CREW_ROLES[role] ? GameState.CREW_ROLES[role].fullName : null;

    if (kind === 'story') {
      return ['KIMURA: "Directive window is open. Every choice writes forward."'];
    }
    if (kind === 'crisis') {
      return ['VASQUEZ: "No delay. Pick and commit."'];
    }
    if (roleName) {
      return [`${roleName.toUpperCase()}: "Standing by for command review."`];
    }
    return ['Crew channel active: morale check complete, all departments on standby.'];
  }

  function normalizeDialogueLines(lines, fallbackLines = []) {
    const candidate = Array.isArray(lines) ? lines : [];
    const normalized = candidate
      .map(line => String(line || '').trim())
      .filter(Boolean)
      .slice(0, 2)
      .map(line => line.slice(0, 180));
    if (normalized.length > 0) return normalized;
    return fallbackLines.length > 0 ? fallbackLines : ['Crew channel active.'];
  }

  function buildFallbackScenarioSkin(scenario = {}) {
    const title = String(scenario.name || scenario.title || 'Operational Directive');
    const narrativeRaw = Array.isArray(scenario.narrative) ? scenario.narrative : [];
    const narrative = narrativeRaw
      .map(line => String(line || '').trim())
      .filter(Boolean)
      .slice(0, 3);
    const choicesRaw = Array.isArray(scenario.choices) ? scenario.choices : [];
    const choices = choicesRaw.slice(0, 4).map(choice => ({
      label: String((choice && choice.label) || 'Acknowledge').slice(0, 60),
      hint: ''
    }));
    return {
      title: title.slice(0, 80),
      narrative: narrative.length > 0 ? narrative : ['Command doctrine review window is open.'],
      choices
    };
  }

  function normalizeScenarioSkin(payload, fallback) {
    const source = payload && typeof payload === 'object' ? payload : {};
    const title = String(source.title || fallback.title || 'Operational Directive').trim().slice(0, 80);
    const narrative = (Array.isArray(source.narrative) ? source.narrative : fallback.narrative || [])
      .map(line => String(line || '').trim())
      .filter(Boolean)
      .slice(0, 3)
      .map(line => line.slice(0, 180));
    const rawChoices = Array.isArray(source.choices) ? source.choices : (fallback.choices || []);
    const choices = rawChoices.slice(0, 4).map((choice, idx) => {
      const fallbackChoice = fallback.choices && fallback.choices[idx] ? fallback.choices[idx] : { label: `Choice ${idx + 1}`, hint: '' };
      return {
        label: String((choice && choice.label) || fallbackChoice.label || `Choice ${idx + 1}`).trim().slice(0, 60),
        hint: String((choice && choice.hint) || fallbackChoice.hint || '').trim().slice(0, 140)
      };
    });
    return {
      title: title || fallback.title,
      narrative: narrative.length > 0 ? narrative : fallback.narrative,
      choices
    };
  }

  class Director {
    constructor(options = {}) {
      this.endpoint = options.endpoint || '/api/director';
      this.timeoutMs = Math.max(1000, Number(options.timeoutMs || 9000));
    }

    async request(type, payload = {}) {
      if (typeof fetch !== 'function') {
        throw new Error('DIRECTOR_FETCH_UNAVAILABLE');
      }
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      try {
        const response = await fetch(this.endpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ type, ...payload }),
          signal: controller.signal
        });
        let data = null;
        try {
          data = await response.json();
        } catch {
          throw new Error(`DIRECTOR_INVALID_JSON_${response.status}`);
        }
        if (!response.ok) {
          const message = data && data.error ? data.error : `DIRECTOR_HTTP_${response.status}`;
          throw new Error(message);
        }
        return data;
      } finally {
        clearTimeout(timer);
      }
    }

    async getMap(gameState) {
      const response = await this.request('MAP', { gameState });
      return normalizeMapNodes(response, Number(gameState && gameState.stage) || 1, Number(gameState && gameState.hull) || 100);
    }

    async getNextCrisis(gameState, node) {
      const response = await this.request('CRISIS', { gameState, node });
      if (!isDirectedCrisisPayload(response)) {
        throw new Error('DIRECTOR_INVALID_CRISIS_PAYLOAD');
      }
      return response;
    }

    async generateDeathLog(gameState, eventLog = []) {
      const response = await this.request('DEATH_LOG', { gameState, eventLog });
      if (!response || typeof response.report !== 'string' || !response.report.trim()) {
        throw new Error('DIRECTOR_INVALID_DEATH_REPORT');
      }
      return { report: response.report.trim() };
    }

    async getConversation(gameState, dialogue = {}) {
      const fallbackLines = buildFallbackDialogueLines(dialogue);
      const response = await this.request('DIALOGUE', { gameState, dialogue });
      return {
        lines: normalizeDialogueLines(response && response.lines, fallbackLines)
      };
    }

    async generateScenario(gameState, scenario = {}) {
      const fallback = buildFallbackScenarioSkin(scenario);
      const response = await this.request('SCENARIO', { gameState, scenario });
      return normalizeScenarioSkin(response, fallback);
    }
  }

  // ---- Expose ----

  return {
    CRISIS_TYPES,
    COMPLICATIONS,
    CREW_UPGRADES,
    SECRET_SCENARIOS,
    STORY_SCENARIOS,
    STAGE_BOSS_SCENARIOS,

    generateCrisis,
    getForecastTease,
    getStageBossScenario,
    generateStageBossCrisis,
    applyActionLocks,
    resolveAction,
    resolveCrisisTimeout,

    getSecretScenario,
    getStoryScenarioForStage,
    resolveStoryScenarioChoice,
    activateUnresponsive,
    resolveSignalFromBelow,
    getRandomCrewUpgrade,
    Director,
    getFallbackMapNodes,
    getFallbackDirectedCrisis,
    buildDirectedCrisis,
    isDirectedCrisisPayload
  };
})();

export default CrisisEngine;

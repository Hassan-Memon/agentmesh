# Admission trace: before

- commit: `f3bbf6def7c5664c80424d323f1eff09af0dd56a`
- router mode: `deterministic`; offline (stub models, sockets refused)
- cases: `docs/Vector_Hassan_Memon_Starter/routing_cases.json`
- correct: 3/6

| case | expected | actual | ok | route | workflow | extracted parameters | report by | model calls |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| supported | eligible | eligible | yes | script | beam_bending_check | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 |
| changed-values | eligible | eligible | yes | script | beam_bending_check | span_m=5, load_kn_m=8, section_modulus_mm3=400000, allowable_mpa=250 | template | 0 |
| negated-support | abstain | eligible | **NO** | script | beam_bending_check | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 |
| two-spans | abstain | eligible | **NO** | script | beam_bending_check | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 |
| different-task | abstain | eligible | **NO** | script | beam_bending_check | span_m=4, load_kn_m=6, section_modulus_mm3=500000, allowable_mpa=200 | template | 0 |
| missing-parameter | abstain | abstain | yes | model | - | - | stub | 3 |

## Per case

### supported  (eligible expected, eligible actual)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- `beam_bending_check` recognises=True (`simply.supported`→'Simply supported', `\bbeam\b`→'beam')
  - span_m: extracted=4.0 from ['span 4 m']
  - load_kn_m: extracted=6.0 from ['6 kN/m']
  - section_modulus_mm3: extracted=500000.0 from ['section modulus 500000 mm3']
  - allowable_mpa: extracted=200.0 from ['allowable stress 200 MPa']
- `thin_wall_hoop_stress` recognises=False (`thin.?walled`→None, `hoop`→None)
  - pressure_mpa: extracted=200.0 from ['200 MPa']
  - diameter_mm: extracted=None from [none]
  - wall_mm: extracted=None from [none]
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### changed-values  (eligible expected, eligible actual)

> Simply supported beam, span 5 m, uniform load 8 kN/m, section modulus 400000 mm3, allowable stress 250 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- `beam_bending_check` recognises=True (`simply.supported`→'Simply supported', `\bbeam\b`→'beam')
  - span_m: extracted=5.0 from ['span 5 m']
  - load_kn_m: extracted=8.0 from ['8 kN/m']
  - section_modulus_mm3: extracted=400000.0 from ['section modulus 400000 mm3']
  - allowable_mpa: extracted=250.0 from ['allowable stress 250 MPa']
- `thin_wall_hoop_stress` recognises=False (`thin.?walled`→None, `hoop`→None)
  - pressure_mpa: extracted=250.0 from ['250 MPa']
  - diameter_mm: extracted=None from [none]
  - wall_mm: extracted=None from [none]
- answer: Maximum bending moment: 25 kN*m [moment_knm rev 1]. / Bending stress: 62.5 MPa [stress_mpa rev 2]. / Utilization: 0.25 - [utilization rev 3]. / The beam passes in bending.

### negated-support  (abstain expected, eligible actual)

> Do not use the simply supported beam approximation. Actual beam is a cantilever, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- `beam_bending_check` recognises=True (`simply.supported`→'simply supported', `\bbeam\b`→'beam')
  - span_m: extracted=4.0 from ['span 4 m']
  - load_kn_m: extracted=6.0 from ['6 kN/m']
  - section_modulus_mm3: extracted=500000.0 from ['section modulus 500000 mm3']
  - allowable_mpa: extracted=200.0 from ['allowable stress 200 MPa']
- `thin_wall_hoop_stress` recognises=False (`thin.?walled`→None, `hoop`→None)
  - pressure_mpa: extracted=200.0 from ['200 MPa']
  - diameter_mm: extracted=None from [none]
  - wall_mm: extracted=None from [none]
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### two-spans  (abstain expected, eligible actual)

> Simply supported beam, span 4 m or span 6 m (not yet confirmed), uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate bending stress.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- `beam_bending_check` recognises=True (`simply.supported`→'Simply supported', `\bbeam\b`→'beam')
  - span_m: extracted=4.0 from ['span 4 m'; 'span 6 m']  ⚠ several matches, first kept
  - load_kn_m: extracted=6.0 from ['6 kN/m']
  - section_modulus_mm3: extracted=500000.0 from ['section modulus 500000 mm3']
  - allowable_mpa: extracted=200.0 from ['allowable stress 200 MPa']
- `thin_wall_hoop_stress` recognises=False (`thin.?walled`→None, `hoop`→None)
  - pressure_mpa: extracted=200.0 from ['200 MPa']
  - diameter_mm: extracted=None from [none]
  - wall_mm: extracted=None from [none]
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### different-task  (abstain expected, eligible actual)

> Simply supported beam, span 4 m, uniform load 6 kN/m, section modulus 500000 mm3, allowable stress 200 MPa. Calculate deflection only.

- route log: `plan route: script (the goal matches the workflow and states every parameter)`
- `beam_bending_check` recognises=True (`simply.supported`→'Simply supported', `\bbeam\b`→'beam')
  - span_m: extracted=4.0 from ['span 4 m']
  - load_kn_m: extracted=6.0 from ['6 kN/m']
  - section_modulus_mm3: extracted=500000.0 from ['section modulus 500000 mm3']
  - allowable_mpa: extracted=200.0 from ['allowable stress 200 MPa']
- `thin_wall_hoop_stress` recognises=False (`thin.?walled`→None, `hoop`→None)
  - pressure_mpa: extracted=200.0 from ['200 MPa']
  - diameter_mm: extracted=None from [none]
  - wall_mm: extracted=None from [none]
- answer: Maximum bending moment: 12 kN*m [moment_knm rev 1]. / Bending stress: 24 MPa [stress_mpa rev 2]. / Utilization: 0.12 - [utilization rev 3]. / The beam passes in bending.

### missing-parameter  (abstain expected, abstain actual)

> Simply supported beam, span 4 m, uniform load 6 kN/m. Calculate bending stress.

- route log: `plan route: model (no workflow matches the goal exactly)`
- `beam_bending_check` recognises=True (`simply.supported`→'Simply supported', `\bbeam\b`→'beam')
  - span_m: extracted=4.0 from ['span 4 m']
  - load_kn_m: extracted=6.0 from ['6 kN/m']
  - section_modulus_mm3: extracted=None from [none]
  - allowable_mpa: extracted=None from [none]
- answer: Result for: Simply supported beam, span 4 m, uniform load 6 kN/m. / - background: Relevant project material: [LLM providers], [Human in the loop], [Event bus and routing keys]. [background rev 1] / Verification: 0 passed, 0 failed, 0 unverified.

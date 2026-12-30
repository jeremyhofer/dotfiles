# What loads a shared machine: the measurements

This page holds the two kinds of run that produce load, with what was measured, moved from SKILL.md without rewording. A pointer such as "rung 0" or a section name in the text means SKILL.md.

- **Browser lanes.** Each lane runs real browsers, so two or more at once, from different sessions,
  can push a shared machine far past its core count. Measured on a 16-core machine: four heavy gates
  at once, two of them browser lanes, put the 1-minute load at 24 to 35, and one lane's tests hit
  their 15 s limit. Ordinary shell suites running alongside added under one core.
- **Stacked parallelism.** A runner that starts 8 suites at once, where some suites start up to 8
  workers of their own, can put 24 workers and more on a 14-CPU machine. Measured on such a Mac:
  an apply's suites ran 50 minutes at a load of about 200 and failed. On a machine whose security
  agents inspect every process launch (about 14 ms of agent CPU per exec there), a suite that
  launches thousands of processes is load in its own right, whatever language it is in. So
  "it is only shell suites" does not rule load out: count the workers every layer starts, and the
  launches, before concluding.

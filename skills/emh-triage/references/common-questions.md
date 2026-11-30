# Common questions — getting started and installation

Start with bounded, read-only evidence. These answers do not diagnose an unobserved installation or endorse a one-size-fits-all setup.

### How should I get to a first working Hermes setup?
Short answer: Start with one profile and one concrete task, then verify one complete run before adding tools, memory providers, messaging, or schedules. EMH Recommendation: add one capability at a time so a failure remains easy to locate. [Hypothesis]
Check: none | none (advice) | none (advice)
Next step: Write down the expected and actual result for that first task; keep any test local and synthetic until an external integration is separately approved. Need your OK? No

### Do I need WSL, or what should I do when a fresh Hermes install fails?
Short answer: Windows can be installed natively with PowerShell; WSL is an alternative, not a universal prerequisite. A fresh-install failure at a download or dependency stage needs the exact operating system, install method, failing step, and redacted error before its cause is known. [Confirmed in installed source]
Check: none | none (advice) | no direct EMH check diagnoses an installer step before Hermes runs
Next step: Follow the current install instructions for the chosen operating system and preserve the first failing stage; do not repeatedly reinstall or delete an environment to clear an unexplained error. Need your OK? No

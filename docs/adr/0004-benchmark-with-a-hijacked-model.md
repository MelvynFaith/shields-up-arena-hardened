# 0004: Benchmark with a hijacked model

Status: accepted, 2026-12-25

## Context

Testing attacks against a real model mixes two questions: did the model resist, and did the controls hold? The answer also changes between runs, costs money and needs a key.

## Decision

The default benchmark replaces the model with a script that does what the attacker wants. An attack that fails was stopped by a control. Each case also runs with the controls off, where it must succeed. As in [AgentDojo](https://arxiv.org/abs/2406.13352), success is read from results and the database, and served requests are counted next to stopped attacks.

A real model can run the same cases with `--model`.

## Consequences

- The result is the same every time, so CI can fail on any change.
- It says nothing about how often a real model would be fooled.
- Someone has to write the attacker's steps for each case.

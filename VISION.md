# Paper Orchestra project vision

**Our goal is to help researchers turn their own research materials into
publication-ready manuscripts whose scientific claims they can verify.**
AI assists with drafting and review. The authors decide what the paper says
and when it is ready to submit.

This document defines the direction of the astronomy-focused Paper Orchestra
fork. The [integration design](design/04-aios-integration.md) describes how we
plan to deliver it through SciCollab.

## The researcher's workflow

An author can start with an existing manuscript or bring research notes,
experimental results, figures and references. They can check a draft immediately
or work through an outline, literature review, writing and refinement. At each
step they can inspect the evidence, compare revisions, edit the result and
choose what to run next.

Consider a team that corrects a measurement after drafting the paper. They
should be able to find the passages that used the old value, see which checks
are out of date and rerun just those checks. A co-author should be able to
review the correction alongside the source and recover the earlier draft.

## What guides our decisions

1. **Scientific integrity.** Trace measurements to the authors' records and
   claims about prior work to passages in the cited papers. Surface missing
   evidence and distinguish the authors' calculations from published values.
2. **Human control.** Make each step independently runnable. Preserve the
   approved draft until an author accepts a revision.
3. **Reproducibility.** Record the input versions, software, model settings,
   outputs and review decisions behind each revision. Preserve the actual
   output because a later model run may produce different wording.
4. **Accessibility.** Keep the local command line and Python interfaces usable
   independently. Give hosted users the same control over individual steps
   through a shared research workspace.
5. **Platform integration.** Make Paper Orchestra a reference scientific
   plugin for SciCollab. Keep manuscript logic here and use the host for
   permissions, execution and artifact storage.

## What we will not automate

- Inventing measurements or filling gaps in experimental evidence.
- Certifying that a claim is true because a number or quotation matches a source.
- Accepting scientific edits or submitting a manuscript on an author's behalf.

## How we will judge success

The long-term test is whether a second research team can use its own materials
to prepare and review a paper without help from the plugin developers.
We should be able to observe all of the following during that trial.

- A reviewer follows a measurement to the underlying result and a literature
  claim to its supporting passage, or sees an explicit evidence gap.
- An author corrects a source, identifies affected checks and preserves
  unrelated approved edits.
- A co-author can identify which revision a report checked and restore the
  previously approved manuscript after rejecting a proposed change.
- The team exports a buildable LaTeX manuscript with figures and bibliography,
  and can explain how it resolved the remaining scientific questions.

## Where we are starting

The [local step runner](README.md#step-by-step-runner-review-between-steps)
and citation checker work today. Hosted execution is the next development goal.
The first milestone is a [text-only factcheck through SciCollab](design/06-factcheck-capability.md).
An authorized user should be able to upload a draft and two sources, run the
check, and retrieve the correct reports after a restart. The
[offline fixture](design/examples/factcheck/) provides the expected result.
This milestone tests the integration before we introduce paid model calls or
document compilation.

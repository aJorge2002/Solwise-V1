"""What a person can do, read from their own saved résumé and corrected by them (2026-12-23).

The résumé is the one kept by the résumé page (``outreach/resume_reader``); nothing is copied out of it but the names of skills
and fields, worked out again each time, and it is never sent anywhere. A skill is only what the résumé names, with the line that
names it. A degree with a future or "expected" date is not a finished degree. The user's own edits always win."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from gambit.opportunities import degrees, tagging
from gambit.opportunities.taxonomy import BY_KEY, DEGREES

ADDED = "You added this."
NONE = "-"   # the person emptied a subject their résumé seemed to give: say no subject at all
_CONTACT = re.compile(r"\S+@\S+|https?://\S+|www\.\S+|(?:\d[\s().+-]*){9,}")


@dataclass(frozen=True)
class Profile:
    skills: dict[str, str] = field(default_factory=dict)    # key -> the résumé line that names it, or ADDED
    fields: dict[str, str] = field(default_factory=dict)
    goals: tuple[str, ...] = ()                             # fields the user wants to move into
    degree: str = ""                                        # highest finished: "" when not known
    student: str = ""                                       # undergraduate | graduate, when studying now
    level_quote: str = ""
    level_sure: bool = True                                 # False: a degree was found with no date, so the person is asked
    subject: str = ""                                       # what the finished degree is in, in the person's words
    subject_fields: tuple[str, ...] = ()
    held: tuple[degrees.Held, ...] = ()                     # each degree with its own subject, highest first
    years: int | None = None                                # years of work, only when the résumé says a number

    def subject_now(self, done: bool) -> str:
        """What the highest finished degree is in, or what they are studying now."""
        return next((h.subject for h in self.held if h.done == done), "")

    @property
    def reading(self) -> str:
        """A short mark of what was read of the person's level, so a changed résumé is asked about again. It holds no words of it."""
        said = "|".join((self.degree, self.student, str(self.level_sure), self.level_quote, *(f"{h.degree}{h.done}{h.subject}" for h in self.held)))
        return hashlib.sha256(said.encode()).hexdigest()[:24] if self.level_quote else ""

    @property
    def empty(self) -> bool:
        return not (self.skills or self.fields or self.goals)

    def edited(self, *, removed: Iterable[str] = (), added: Iterable[str] = (), goals: Iterable[str] = (), degree: str = "", student: str = "", subject: str = "", study: str = "") -> Profile:
        gone = set(removed)
        skills = {k: q for k, q in self.skills.items() if k not in gone}
        fields = {k: q for k, q in self.fields.items() if k not in gone}
        for key in added:
            if key in BY_KEY and key not in skills and key not in fields:
                (fields if BY_KEY[key].kind == "discipline" else skills)[key] = ADDED
        out = replace(self, skills=skills, fields=fields, goals=tuple(g for g in dict.fromkeys(goals) if g in BY_KEY and BY_KEY[g].kind == "discipline"))
        if degree in DEGREES or student:
            out = replace(out, degree=degree if degree in DEGREES else out.degree, student="" if student == "no" else student or out.student, level_quote=ADDED, level_sure=True)
        return out._with_subjects(" ".join(subject.split()), " ".join(study.split()))

    def _with_subjects(self, subject: str, study: str) -> Profile:
        """The degrees in line with what the person chose: a level they set by hand has only the subject they gave it, or the one their
        résumé gives that same level."""
        finished = [h for h in self.held if h.done and degrees.RANK[h.degree] <= degrees.RANK.get(self.degree, 9)]
        now = [h for h in self.held if not h.done] if self.student else []
        if self.degree not in ("", "none") and not any(h.degree == self.degree for h in finished):
            finished = [degrees.Held(self.degree), *finished]
        if self.student and not now:
            now = [degrees.Held("bachelors" if self.student == "undergraduate" else "masters", done=False)]
        said = lambda h, words: replace(h, subject="" if words == NONE else words, fields=() if words == NONE else degrees.fields_of(words))  # noqa: E731
        if subject and finished:
            finished = [said(finished[0], subject), *finished[1:]]
        if study and now:
            now = [said(now[0], study), *now[1:]]
        top = finished[0] if finished else now[0] if now else None
        return replace(self, held=tuple(sorted((*finished, *now), key=lambda h: (-degrees.RANK[h.degree], h.done))), subject=top.subject if top else "", subject_fields=top.fields if top else ())


_WORK_YEARS = re.compile(r"\b(\d{1,2})\s?\+?\s?(?:years?|yrs?)\b(?! old)(?=.{0,60}\b(?:experience|industry|working|engineer|scientist|research|develop))|"
                         r"(?<=, )(?<=[a-z], )(\d{1,2})\s?\+?\s?years?\b(?! old)", re.I)


_WISH = re.compile(r"^(?:(?:research |career |professional )?(?:interests?|goals?|objectives?)\b\s*:?|(?:seeking|looking for|hoping to|i want to)\b)", re.I)


def from_resume(text: str, *, today: str) -> Profile:
    rows = [(_CONTACT.sub(" ", line[:tagging.LONGEST_LINE]).strip(" \t-*•"), "") for line in str(text or "").splitlines()]
    rows = [r for r in rows if r[0]]
    # "Interests: moving into biostatistics" is a wish, and says nothing of what the person has done (science audit 2, N19)
    done = [r for r in rows if not _WISH.search(r[0])]
    hits = tagging.term_hits(done)
    level = degrees.read([r[0] for r in rows], today)
    return Profile({k: q for k, (_, q, _) in hits.items() if BY_KEY[k].kind != "discipline"}, {k: q for k, (_, q, _) in hits.items() if BY_KEY[k].kind == "discipline"},
                   (), level.degree, level.student, level.quote, level.sure, level.subject, level.fields, level.held,
                   max((n for r, _ in rows for m in _WORK_YEARS.finditer(r) if (n := int(m[1] or m[2])) <= 45), default=None))

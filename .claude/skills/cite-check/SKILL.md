---
name: cite-check
description: Check every case citation in a brief, memo or draft with Redline before it is filed or relied on. Use whenever you write or review US case citations.
---

# Check citations with Redline

1. Call `check_citations` with the full text (the draft you wrote, or the file the user gave you).
2. For each citation, act on the verdict:
   - **FABRICATED**: the citation cannot be right. Do not keep it. Look the case up with
     `search_cases` by name: if it exists, replace the citation with the one returned; if not,
     remove the proposition or tell the user it has no support.
   - **VERIFIED, overruled**: do not cite it as current law. Say what overruled it, or cite the
     overruling case instead.
   - **VERIFIED, caution**: the case rests on an overruled decision (shown in `stands_on`). Check
     that the brief does not use it for that rule.
   - **UNVERIFIABLE**: Redline could not prove anything either way: the reporter is outside its data,
     the case is newer than its data (`/api/coverage` gives the last volume of each reporter), or the page map cannot prove a fake there. It is
     not evidence of a fake; tell the user it was not checked and needs checking by hand.
   - When you need authority for a proposition, call `find_authority` instead of citing from memory:
     it returns real cases described in the words of the courts that cited them.
3. Act on `quotes`, the quotations compared with the opinions:
   - **ALTERED**: replace the quotation with the court's words (`passage`), or mark the change with brackets or an ellipsis.
   - **WRONG_CASE**: credit it to the case Redline names, after checking that the case fits the point.
   - **NOT_FOUND**: remove the quotation marks or the quotation. Never reword it until it passes.
   - **NOT_CHECKED**: say so, with the reason. It is not evidence of a fake.
   - **`pin.verdict` WRONG_PAGE**: change the pin cite to `pin.found`, whatever the verdict on the words.
   - Read `notes`: for example, words from a dissent. A quotation that MATCHES may still not support the point.
4. Run `check_citations` again on the revised text, and report the summary line to the user.
5. If the user wants something to keep or show, run `redline record <brief>` in a shell. It writes a PDF that
   names the real case on each cited page and can be checked with `redline rerun`. It is not a certification.
5. If they need something to sign and attach to a filing, run `redline certify <brief>`. It leaves the statement, the
   signature and every unsettled citation to them. Never sign it, or fill in where a citation was found, for them.
6. If the user asks what their court requires about AI, call `court_ai_rules`. Quote its wording exactly, give the link,
   and never read "nothing on file" as "no rule".

Never describe a citation as verified unless Redline returned VERIFIED for it.

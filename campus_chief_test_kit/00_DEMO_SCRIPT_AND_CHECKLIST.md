# Campus Chief of Staff: Demo Video Plan (~6-7 min)

Today in the app's world: **Sat Dec 5, 2026.** All test dates are built around that,
so your Dashboard will have real content on screen.

## Files in this kit
| File | Used on page | Purpose |
|------|--------------|---------|
| 01_academic_calendar_2026-27.pdf | Calendar Parser | Text PDF with ruled tables. 20 dated events + 3 vague rows (should NOT get dates) |
| 02_scanned_dept_calendar_OCR.pdf | Calendar Parser | Image-only PDF with no text layer. Needs Tesseract. 6 events |
| 03_CS301_Assignment3.pdf | Documents, Chat | Deadline Dec 12, rubric, late policy |
| 04_CS301_Syllabus.pdf | Documents, Chat | Office hours, grading, attendance |
| 05_Student_Handbook_Excerpt.pdf | Documents, Chat | Library, fees, scholarship rules |
| 06_Student_Profile_FormEvidence.pdf | Documents, Forms | Evidence source for form answers |
| 07_test_emails.txt | Emails | 8 emails: clear, relative, multi, noise, ambiguous |
| 08_google_form_spec.md | Forms | How to build the fake form + 2 trap questions |
| 09_quick_notes_and_chat_questions.md | Quick Note, Chat, Search | Copy-paste inputs |

## Pre-recording checklist (do this off camera)
- [ ] Fresh data: set `DATA_DIR` to a new folder (or delete `~/.campus_chief/`) so the demo starts clean
- [ ] `.env` has a working LLM key (Groq). Do one dry-run chat to confirm
- [ ] `tesseract --version` works
- [ ] Backend (port 8000) and Streamlit (8501) both up; open `http://127.0.0.1:8000/docs` to confirm API is alive
- [ ] Chrome debug session on 9222, signed in, form already created (see file 08)
- [ ] Browser zoom 110-125%, close notifications, hide bookmarks bar, 1080p recording
- [ ] **Upload everything once as a dry run, then wipe and redo on camera**, so you know what to expect
- [ ] Remove any real email/API keys from visible screens

## Suggested video flow
1. **Intro (20s).** One line: "local-first chief of staff for campus life". Show empty Dashboard.
2. **Calendar Parser (90s).** Upload 01. Show candidate events + evidence. Point out the 3 vague "Third Week of July / TBA" rows were NOT given invented dates (your stated limitation, as a feature). Edit one event, commit a selection. Quick bonus: upload 02 (scanned) and say "no text layer, local OCR kicks in".
3. **Dashboard (30s).** Go back; select Dec 7 / Dec 14 to show committed events.
4. **Documents + Knowledge Search (60s).** Upload 03-06. Search "late submission penalty".
5. **Chat (60s).** Ask 3 good questions with citations, then one out-of-scope question to show it refuses to guess.
6. **Emails (75s).** Paste email 1, 4 (multi-deadline), then 5 (noise: nothing extracted). 
7. **Approvals (45s).** Approve one, edit one, reject one. Show only approved actions execute. 
8. **Quick Note (30s).** Notes 1 and 4.
9. **Forms (75s).** Inspect, prepare, evidence citations, blank trap answers, show real form has 0 responses.
10. **Model logs (20s).** Show llm_outputs.jsonl in Calendar Parser. "Everything the model did is auditable."
11. **Outro (15s).** Mention MCP server + REST API.

## Things you might have forgotten to test
- **Duplicate upload:** upload 03 twice. Does it dedupe or double-index? Know the answer before filming.
- **Committing the same calendar twice:** duplicate events on the Dashboard?
- **Rejecting an action:** confirm a rejected item never executes.
- **Empty states:** Dashboard on a day with nothing; Chat with zero documents.
- **Delete a document:** then re-ask Chat; the answer must no longer cite it.
- **Restart persistence:** stop and restart both servers. Is everything still there? (SQLite + Chroma)
- **Bad file:** upload a `.txt` renamed `.pdf`, or a blank PDF; the app should fail gracefully, not crash.
- **Missing LLM key / no network:** make sure the error shows in llm_errors.jsonl and the UI stays alive.
- **API sanity:** `curl http://127.0.0.1:8000/docs` and one `GET` on a schedule route, to prove REST works.
- **Timezone:** deadlines like 11:59 PM should not shift to the next day (IST vs UTC), so check Dec 12 on the Dashboard.
- **DD/MM vs MM/DD:** email 7 (08/12/2026).
- **MCP server:** if you mention it, run it once beforehand; skip it in the video if you haven't verified it.

## Tips for a good recording
- Narrate what the app is *doing*, not just clicking ("evidence shown so I can verify").
- Pause 1-2 seconds after each result so viewers can read it.
- Don't wait on slow model calls: cut or speed up in editing.
- Keep one failure case in. A "nothing extracted, correctly" moment builds trust.

## Added: timetable and conflict-rejection files
| File | Expected behaviour |
|------|--------------------|
| 10_class_timetable_Sem5.pdf | First timetable upload: ACCEPTED (10 weekly slots) |
| 11_class_timetable_ALT_should_be_rejected.pdf | Second timetable: REJECTED while 10 is active |
| 12_academic_calendar_CONFLICTING_should_be_rejected.pdf | After 01 is committed: REJECTED (4 conflicts: final exams Dec 14->15, Dec 18->19, hostel fee Dec 20->22, classes begin Jan 11->12) |
| 13_academic_calendar_ADDON_should_merge.pdf | After 01 is committed: ACCEPTED, 2 duplicates skipped, 2 new events added (Apr 5, Apr 30) |

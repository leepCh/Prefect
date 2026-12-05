# Fake Google Form: "Resume Workshop Registration"

Create this in Google Forms (takes ~3 minutes). **Do not link a Sheet.** Keep it
unsigned-in-required off, and set responses to accept. Title it:
**Resume Workshop Registration - Northfield Career Services**

The questions are designed so the answers can be found in
`06_Student_Profile_FormEvidence.pdf`, plus **two traps** to show the app
doesn't make things up.

| # | Question | Type | Required | Evidence in profile? |
|---|----------|------|----------|----------------------|
| 1 | Full Name | Short answer | Yes | Yes: Aarav Sharma |
| 2 | Roll Number | Short answer | Yes | Yes: NIT21CS047 |
| 3 | College Email | Short answer | Yes | Yes |
| 4 | Phone Number | Short answer | Yes | Yes |
| 5 | Programme / Branch | Dropdown: CSE, ECE, ME, Civil, Other | Yes | Yes: CSE |
| 6 | Year of Study | Multiple choice: First / Second / Third / Final | Yes | Yes: Third |
| 7 | Current CGPA | Short answer | Yes | Yes: 8.72 |
| 8 | Which skills do you have? | Checkboxes: Python, Java, SQL, React, Docker, Machine Learning, C++ | No | Yes: Python, SQL, React, Docker, ML |
| 9 | Preferred workshop slot | Multiple choice: Saturday morning / Saturday afternoon / Sunday morning | Yes | Yes: Saturday morning |
| 10 | Dietary preference (lunch provided) | Multiple choice: Vegetarian / Non-vegetarian / Vegan | Yes | Yes: Vegetarian |
| 11 | Briefly describe a project you are proud of | Paragraph | No | Yes: Campus Chief of Staff |
| 12 | **TRAP:** Passport Number | Short answer | No | **No evidence.** App should leave blank / flag as needing user input |
| 13 | **TRAP:** Do you have a referral from a faculty member? If yes, name them | Short answer | No | **No evidence.** Should not invent a name |

## What to show in the video
1. Paste the form URL in **Forms** page, hit inspect.
2. App lists the 13 questions with types and options.
3. Prepare answers: filled ones show **evidence citations** from the profile PDF.
4. Q12 and Q13 are left empty / flagged. Point this out: "it doesn't hallucinate."
5. Open the real form in Chrome to prove **nothing was submitted** (0 responses).

## Chrome setup (required, do this BEFORE recording)
```bash
# macOS
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222 --user-data-dir="$HOME/chrome-debug"
# Windows
"C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="%USERPROFILE%\chrome-debug"
# Linux
google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/chrome-debug"
```
Sign in to Google in that window, open the form once, then leave it running.
Sanity check: visit http://localhost:9222/json in another tab. You should see JSON.

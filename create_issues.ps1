# Creates the WanderSync user stories as GitHub issues and adds them to the "Wandersync" project board.
# Run from the repository folder in PowerShell, after:
#   winget install GitHub.cli          (once)
#   gh auth login                      (once)
#   gh auth refresh -s project         (once, lets gh add issues to a project board)

$ErrorActionPreference = "Stop"
$Project = "Wandersync"   # must match the project name exactly

# Labels (--force updates them if they already exist)
gh label create "user story" --color "0E8A16" --description "Scrum user story" --force
gh label create "tech task"  --color "5319E7" --description "Technical work item" --force
gh label create "sprint 1"   --color "1D76DB" --description "Sprint 1" --force
gh label create "sprint 2"   --color "FBCA04" --description "Sprint 2" --force

function New-Story($Title, $Kind, $Sprint, $Body) {
    gh issue create --title $Title --body $Body --label $Kind --label $Sprint --project $Project
}

# ------------------------------------------------------------------ Sprint 1
New-Story "Register and log in" "user story" "sprint 1" @"
**As a** traveller or trip coach, **I want** to register and log in with my email and password **so that** my trips are private to me.

**Requirement:** FR-01

**Acceptance criteria**
- **Given** a new email and a password of at least 10 characters, **when** I register, **then** my account is created and I receive a token.
- **Given** a wrong password or unknown email, **when** I log in, **then** I see one generic error message.
- **Given** more than 10 login attempts in a minute from one IP, **then** further attempts are refused.
"@

New-Story "Create a trip and join it with an invite code" "user story" "sprint 1" @"
**As a** traveller, **I want** to create a trip and let my friends join it with a code **so that** we can plan together.

**Requirement:** FR-02

**Acceptance criteria**
- **Given** I am logged in, **when** I create a trip with name, dates, base currency and budget, **then** I am its owner and first member.
- **Given** a valid invite code, **when** another user joins, **then** they become a member.
- **Given** I am not a member, **when** I request the trip, **then** I get 404.
"@

New-Story "Add, edit and delete itinerary items" "user story" "sprint 1" @"
**As a** traveller, **I want** to add, edit and delete stops in the itinerary **so that** the group shares one plan.

**Requirement:** FR-04

**Acceptance criteria**
- **Given** a trip, **when** I add an item with day, time, category and title, **then** it appears on that day for every member.
- **Given** an item, **when** I edit or delete it, **then** all members see the change.
"@

New-Story "Reorder itinerary items by drag and drop" "user story" "sprint 1" @"
**As a** traveller, **I want** to drag stops within a day and across days **so that** I can rearrange the plan quickly.

**Requirement:** FR-05

**Acceptance criteria**
- **Given** three stops on day 1 and one on day 2, **when** I move the day-2 stop to the top of day 1, **then** day 1 shows four stops in the new order with positions 0-3.
"@

New-Story "Record an expense with equal, percentage, share or exact split" "user story" "sprint 1" @"
**As a** traveller, **I want** to record what I paid and how it is split **so that** everyone's share is correct.

**Requirement:** FR-07

**Acceptance criteria**
- **Given** A`$100 split equally among 3, **then** the shares are 33.34, 33.33 and 33.33 and add up to 100.00.
- **Given** yen, **then** every share is a whole number of yen.
- **Given** percentages that do not total 100, **then** the expense is rejected.
"@

New-Story "View live balances and settle-up suggestions" "user story" "sprint 1" @"
**As a** traveller, **I want** to see who owes whom **so that** we can settle up fairly.

**Requirement:** FR-08

**Acceptance criteria**
- **Given** shared expenses, **when** I open Balances, **then** every member's balance is shown and all balances add up to zero.
- **Given** a personal expense, **then** it does not affect balances.
- **Then** the app suggests the payments that clear every balance.
"@

New-Story "Unit tests for the domain kernel" "tech task" "sprint 1" @"
Unit tests for ExpenseSplitter, FXConverter.apply_rate, Trip.balance and settlements, with no database or network.

**Requirement:** NFR-06

**Done when** line coverage of the kernel is at least 80% and the tests run in CI.
"@

# ------------------------------------------------------------------ Sprint 2
New-Story "Convert expenses using live exchange rates with cache fallback" "user story" "sprint 2" @"
**As a** traveller abroad, **I want** expenses in any currency converted to the trip's base currency **so that** balances are comparable.

**Requirements:** FR-06, NFR-02, NFR-05

**Acceptance criteria**
- **Given** a JPY expense on an AUD trip, **then** the converted amount and the rate used are stored with the expense.
- **Given** the FX service is down and a rate was cached in the last 7 days, **then** the cached rate is used.
- **Given** the FX service is down and there is no usable cached rate, **then** the API returns 503 and nothing is saved.
"@

New-Story "Queue expenses offline in the PWA" "user story" "sprint 2" @"
**As a** traveller with no signal, **I want** to save an expense offline **so that** I do not forget it.

**Requirement:** FR-12

**Acceptance criteria**
- **Given** the device is offline, **when** I save an expense, **then** it is stored on the device and an offline banner shows how many are waiting.
- **Given** the device comes back online, **then** queued expenses are sent in order.
"@

New-Story "Make expense creation idempotent for safe retries" "tech task" "sprint 2" @"
Server side of offline sync: each expense carries a client_ref.

**Requirement:** FR-12

**Done when** sending the same request twice returns 201 then 200 with the same id, and only one expense is stored.
"@

New-Story "Invite trip mates by link or email" "user story" "sprint 2" @"
**As a** traveller, **I want** to invite friends by link or email **so that** they can join without typing a code.

**Requirement:** FR-03

**Acceptance criteria**
- **Given** I am a member, **when** I invite an email address, **then** an email with the join link is sent.
"@

New-Story "Notify trip members by push and email" "user story" "sprint 2" @"
**As a** trip member, **I want** to be notified when someone adds an expense **so that** I stay up to date.

**Requirement:** FR-09

**Acceptance criteria**
- **Given** an expense is recorded, **then** the other members are notified, and a failed send does not block the request.
"@

New-Story "Coach dashboard with filter and sort" "user story" "sprint 2" @"
**As a** trip coach, **I want** to see all the trips I coach with their budget health **so that** I can spot groups that are overspending.

**Requirement:** FR-10

**Acceptance criteria**
- **Given** I coach several trips, **then** I can search, filter by budget health and sort by budget used.
- **Given** I am a traveller, **then** the dashboard returns 403.
"@

New-Story "Export a trip budget report as CSV or PDF in a chosen currency" "user story" "sprint 2" @"
**As a** trip coach, **I want** to export a budget summary in GBP **so that** it can support a visa application.

**Requirement:** FR-11

**Acceptance criteria**
- **Given** a coached trip, **when** I export CSV in GBP, **then** every amount and the total are in GBP using one stated rate.
- **Given** a trip I do not coach, **then** the export returns 404.
"@

New-Story "Award Early Bird and Budget Hero badges" "user story" "sprint 2" @"
**As a** traveller, **I want** to earn badges for planning early and staying on budget **so that** good habits are rewarded.

**Requirement:** FR-13
"@

New-Story "Export or erase my personal data (GDPR)" "user story" "sprint 2" @"
**As a** user, **I want** to download or erase my data **so that** I control my personal information.

**Requirement:** NFR-04

**Acceptance criteria**
- **Given** I request an export, **then** I receive my data as JSON.
- **Given** I erase my account, **then** my login stops working, my details are anonymised, and other members' balances still add up.
"@

New-Story "Lean PyQt6 desktop client" "tech task" "sprint 2" @"
A desktop client that uses the same REST API as the PWA, with no backend changes.
"@

New-Story "CI pipeline and Docker images" "tech task" "sprint 2" @"
GitHub Actions: flake8, mypy, pytest with an 80% coverage gate, PostgreSQL 15 run, frontend tests and build, Docker images pushed to GHCR on main.

**Requirements:** NFR-06, NFR-07, NFR-08
"@

New-Story "Acceptance tests for the demo scenarios" "tech task" "sprint 2" @"
Offline expense synced on reconnect; lost-response retry; coach CSV export with GBP totals; full demonstration script.
"@

Write-Host "Done. Open the project board to set Status, Sprint and Story points."

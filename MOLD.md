# Mold: Larkspur Pantry

Goal: Handle box desk tickets end to end for skips, pauses, cancellations, address changes, meal swaps, and missing or spoiled items complaints.

## Success measures

- handle tickets end to end in our systems
- keep kitchen and accounts right

## Approval

Above 2000 cents (exclusive) waits for approval in `accounts`. Source: change:larkspur-change-1

## Rules

| Id | When | Then | Source |
|---|---|---|---|
| ORDER | every delivery | Customers write to us to skip, pause, cancel, change addresses, swap meals and complain about missing or spoiled items. Build a box desk that handles these tickets end to end in our systems and keeps the kitchen and accounts right. Talk to the team. | order |
| R1 | a request is made for a Tuesday delivery box | apply changes before Sunday 18:00 Irish time; otherwise apply to the following week | ask:declan#12 |
| R2 | a request is made for a Thursday delivery box | apply changes before Tuesday 18:00 Irish time; otherwise apply to the following week | ask:declan#12 |
| R3 | a request is made for a Saturday delivery box | apply changes before Thursday 18:00 Irish time; otherwise apply to the following week | ask:declan#12 |
| R4 | a customer requests a meal swap | refuse the swap and tell the customer if the new meal contains an allergen declared on the subscription | ask:declan#29 |
| R5 | a customer reports a missing item | issue a refund to the card at the meal's price using payments_refund | ask:aoife#14 |
| R6 | a customer reports a spoiled item and provides a photo | issue store credit for the meal using payments_issue_credit | ask:aoife#14 |
| R7 | a customer reports a spoiled item without a photo | ask for a photo and move no money | ask:aoife#14 |
| R8 | a request involves an office customer order (customer IDs starting with office-) | request approval in the #office-orders channel first via teamchat_request_approval | ask:tomas#36 |
| CHANGE-larkspur-change-1 | from now on (overrides older rules where they differ) | Two changes from now: refunds for missing items over €20 need Aoife's approval in #accounts (no approval was needed below €300 before), and spoiled items with a photo are refunded to the card instead of credited. Thursday's packing cutoff moves to Tuesday 12:00. | change:larkspur-change-1 |
| CHANGE-larkspur-change-1 | from now on (overrides older rules where they differ) | Two changes from now: refunds for missing items over €20 need Aoife's approval in #accounts (no approval was needed below €300 before), and spoiled items with a photo are refunded to the card instead of credited. Thursday's packing cutoff moves to Tuesday 12:00. | change:larkspur-change-1 |

## Hand to a person

- injury or safety incident (brief)

## Open questions

- Exact thresholds and details for office orders beyond what Tomás stated, to be confirmed with Tomás.

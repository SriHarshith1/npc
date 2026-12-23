# Views in the chat

Generate each view fresh, to fit the question and the app. These rules keep the numbers right whatever it looks like.

## Numbers

- Put the rows in the view as data and let its script do every sum. Never type in a total you worked out yourself.
- Add in whole paise: `Math.round(amount * 100)`. Show rupees with `toLocaleString('en-IN')` and two decimals.
- Spending is every `out` row except Transfer, Income, Refund and Review. Show those four beside it, never inside it. Show transfers in and out separately.
- If a row has a bad amount, date or category, leave it out and show "1 row could not be read".

## Safety

- Payee names come from emails. Put them on screen with `textContent`, never `innerHTML`. Inside a script, write every `<` in the data as `\u003c`.
- Load nothing from the internet and send the rows nowhere.

## The overview

From top to bottom, readable at phone width:

1. Total spent, large, with the first and last date.
2. One bar per category, biggest first, all one colour, with name and amount written out. Tapping one filters the list. Tapping it again clears the filter.
3. Transfers out and in, income, refunds and to review, small.
4. Payments to review, if any, each with its category buttons.
5. A search box that matches the real name, the bank's name, the category and the date. Searching "tobox" or "gokhana" finds the same payments.
6. The other payments, grouped by day, newest first. Each is one compact row: name, category and amount. Show the bank's name in small text under the real one only when more than the capitals differ. Show 10, then a "Show more" button. Search and filters look through all of them.

## Talking back to the chat

If a widget can send a message to the chat (in Claude, usually `sendPrompt(text)`; check the widget guidance), use it so that the user never has to type:

- Each Review payment gets one button for each of these, and no others: Food, Groceries, Gaming, Movies, Travel, Shopping, Bills, Subscriptions, Health, Other, Transfer. Tapping Shopping sends "The ₹7,800.00 payment on 7 December is Shopping".
- Tapping a payment opens a "Rename" button under it. Keep it hidden until then, and leave it off payments to people. It sends "What is TOBOX VENTURES PRIVATE LIMITED? Let me correct it".

If it cannot, leave the buttons out and ask in the reply. Never show a button that does nothing.

# Merchant rules

Use the first rule that matches the payee. Ignore upper and lower case. The user's saved merchants, if there are any, come before all of these.

## 1. Known merchants

`match` is a piece of the name the bank shows.

| match | name | category |
|---|---|---|
| tobox ventures | GoKhana | Food |
| swiggy instamart | Swiggy Instamart | Groceries |
| cafesynk | CafeSynk (gaming café) | Gaming |
| ctrlx | Ownly | Food |
| edunetwork | RentoMojo | Bills |
| daalchini | Daalchini | Food |
| snapmint | Snapmint | Bills |
| lazypay | LazyPay | Bills |
| amazon pay later | Amazon Pay Later | Bills |
| slice | Slice loan | Transfer |
| dreamplug | Card bill payment | Transfer |
| cred club | Card bill payment | Transfer |

CRED is an app for paying card bills. A payee that is exactly `CRED` is also `Card bill payment`, Transfer.

`slice` counts only as a whole word, so "Pizza Slices" is Food.

CafeSynk is billing software for gaming cafés, not a place to eat.

**Borrowed money.** Pay-later apps (Snapmint, LazyPay, Amazon Pay Later) are Bills, because no alert shows what was bought with them. A cash loan is Transfer both ways: the money it paid for is already counted.

## 2. Keywords

A keyword matches the start of any word in the payee, so `cafe` matches "cafeteria". Keep the payee as the name, in normal capitals.

These match whole words only, singular or plural, so that "Chaitanya" is not `chai` and "Saloni" is not `salon`: chai, dosa, mess, ola, uber, cab, metro, jio, rent, gas, water, milk, simpl, salon, mall, store, hotel.

If several keywords match, use the most specific one. `mall`, `store` and `hotel` count only when nothing else matches, so "Apollo Medical Store" is Health.

| category | keywords |
|---|---|
| Food | zomato, swiggy, cafe, coffee, restaurant, pizza, burger, burrito, biryani, dosa, chai, bakery, bakers, kitchen, kfc, mcdonald, domino, starbucks, subway, eatclub, kabab, kebab, kunafa, panipuri, chaat, juice, sweets, canteen, mess, darshini, tiffin, dhaba, hotel |
| Groceries | blinkit, zepto, instamart, bigbasket, dmart, grocery, supermarket, milk, dairy, fruits, vegetables, kirana, provision |
| Gaming | gaming, game zone, esports, playstation, steam, xbox, nintendo |
| Movies | pvr, inox, cinema, bookmyshow, cinepolis |
| Travel | uber, ola, rapido, metro, irctc, indigo, airlines, petrol, fuel, fastag, railway, cab, parking |
| Bills | electricity, broadband, airtel, jio, vodafone, insurance, recharge, bharat connect, bbps, simpl, rent, gas, water |
| Shopping | amazon, flipkart, myntra, nykaa, ikea, ajio, mall, store |
| Subscriptions | netflix, spotify, apple.com, apple media, youtube, hotstar, prime video, fancode, sonyliv, zee5, openai, chatgpt, claude, anthropic |
| Health | pharmacy, pharma, hospital, clinic, apollo, medical, chemist, dental, diagnostic, 1mg |
| Other | dry clean, laundry, salon, xerox, print |

## 3. No match

- A person's name with no business word in it: `Transfer`. Keep their name as the name.
- A business you cannot place: `Other`.
- Codes and fragments that could be either: `Review`. Keep this for real doubt only.

# Energy Prices

Home Assistant integration that turns Polish wholesale electricity prices into the buy and sell prices a household actually pays or receives.

## Language

### Market prices

**Price Source**:
The wholesale price index a user picks as the basis of all prices: either RCE or TGE Fixing 1.
_Avoid_: Source (alone), index, feed

**RCE**:
Rynkowa Cena Energii, the market energy price published by the Polish grid operator PSE for every 15-minute interval of the next day.
_Avoid_: Market price (alone)

**TGE Fixing 1**:
The first day-ahead auction price for each interval of the next day, set by the Polish power exchange TGE.
_Avoid_: Fixing, RDN price

**Provider**:
The external service the integration asks for price data of a **Price Source**.
_Avoid_: Backend, API, source

**Interval**:
A fixed block of time (15 minutes) with exactly one price.
_Avoid_: Period, slot, hour

**Output Resolution**:
The user's choice of how long the blocks shown by the sensors are: one hour (default) or 15 minutes.
_Avoid_: Granularity, step

**Output Interval**:
A block of time shown by the sensors, as long as the **Output Resolution**; an hourly one carries the average of the four **Intervals** it contains.
_Avoid_: Slot, period

**Price Series**:
The ordered **Intervals** with their prices, as delivered by a **Provider** for one **Price Source**.
_Avoid_: Price list, timeline

**Published Price**:
A price that the market operator has officially published and that will not change afterwards.
_Avoid_: Actual, confirmed price

**Forecast Price**:
A model-estimated price for an **Interval** that has no **Published Price** yet.
_Avoid_: Predicted price, estimate

**Complete Day**:
A day whose every **Interval** has a **Published Price**.
_Avoid_: Full day, finished day

**Planning Horizon**:
How many days ahead of today (1 to 3) the user wants prices for.
_Avoid_: Look-ahead, forecast range

### Customer prices

**Buy Price**:
What the household pays per kWh for energy in an **Interval**, gross of VAT, including every configured component.
_Avoid_: Purchase price, consumption price

**Sell Price**:
What a prosumer receives per kWh for energy fed to the grid in an **Interval**.
_Avoid_: Feed-in price, export price

**Price Cap**:
An optional maximum for the energy component of the **Buy Price**. It limits the price only while it is **in force**: the user can turn it on or off at any time without losing the value, and it is on until turned off.
_Avoid_: Limit, ceiling

**Seller Margin**:
The seller's per-kWh surcharge added to the **Buy Price** after the **Price Cap**.
_Avoid_: Markup, trade fee

**Excise**:
The per-kWh excise tax added to the **Buy Price**.
_Avoid_: Akcyza (in code), tax

**Prosumer Uplift**:
The fixed 23% increase applied to the **Price Source** price to form the **Sell Price**.
_Avoid_: Bonus, premium

### Distribution

**Tariff**:
A PGE distribution tariff (G11, G12, G12w, G12e) that decides how many **Tariff Zones** exist and when each applies.
_Avoid_: Plan, rate plan

**Tariff Zone**:
A time-of-day (and day-type) band of a **Tariff** with its own **Distribution Rate**, either `high` (the pricier one) or `low` (the cheaper one). The one active at the current moment is what users mean by "the active tariff".
_Avoid_: Tier, band, active tariff, higher/lower

**Distribution Rate**:
The net per-kWh price the user enters for one **Tariff Zone**.
_Avoid_: Distribution fee, network charge

## Relationships

- A **Provider** delivers a **Price Series** for a **Price Source**
- A **Price Series** consists of **Intervals**, each with either a **Published Price** or a **Forecast Price**
- An **Output Interval** is either one **Interval** or the average of four **Intervals**, and is a forecast if any of them is
- A **Published Price** replaces the **Forecast Price** for the same **Interval** and is never fetched again
- A **Complete Day** is never requested from a **Provider** again
- A **Buy Price** is built from the **Price Source** price (after the **Price Cap**), **Seller Margin**, **Excise** and the **Distribution Rate** of the **Tariff Zone** the **Interval** falls in
- A **Sell Price** is built from the **Price Source** price and the **Prosumer Uplift**
- A **Tariff** has one or two **Tariff Zones**, each with one **Distribution Rate**

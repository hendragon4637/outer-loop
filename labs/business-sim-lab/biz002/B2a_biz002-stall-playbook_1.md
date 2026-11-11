# biz002-stall-playbook/1 (B2a) -- hypothesis from 4 DEV seeds; not validated; source: ai-factory:fx-playbook call 1 of <=2
1. Demand D for a period = sales + lost sales (stockout already counted in lost sales).
2. D_hat = mean of D over last 2 periods. No single period gets >50% weight.
3. Period 1: order 55, price 8.5.
4. Later periods: order = max(0, round(0.9*D_hat) - stock). Spoilage already in stock.
5. Rival drop: if value-rival price is >=0.8 below its previous-period price, use 0.3*D_hat for that order. Do not raise price that period.
6. Base price = value-rival price + 1.5, clamp 7-10, steps of 0.5. Move at most 0.5 from last price.
7. Price test: if last period lost sales >=30% of D, stocked out, and rule 5 not triggered, add +0.5 to base price. Revert if next D falls >=30% with no rival change.
8. After a period with leftover stock, never raise order target. Order only shortfall against D_hat.
9. Last period (6): target stock = 0.8*min(D of last 2 periods). Leftover salvages at 2.75 vs cost 5.5.
10. Cash floor: require cash - 60 - 5.5*order - 0.5*stock >= 75. Cut order until it holds.
11. Upgrade: consider only periods 1-3, only if D_hat>=90, cash after 120 cost passes rule 10, and ~40+ extra units over remaining periods repay it at margin ~3. No DEV evidence on uplift: default no upgrade.
12. Exit only if no order level satisfies rule 10 and projected profit is below salvage.

from __future__ import annotations
import argparse, json, time
from pathlib import Path
import mesa

class WealthAgent(mesa.Agent):
    def __init__(self, model):
        super().__init__(model); self.wealth = 1
    def step(self):
        if self.wealth:
            other = self.random.choice(self.model.agents)
            other.wealth += 1; self.wealth -= 1

class WealthModel(mesa.Model):
    def __init__(self, n=10, seed=1):
        super().__init__(seed=seed)
        for _ in range(n): WealthAgent(self)
    def step(self): self.agents.shuffle_do("step")

class Provider(mesa.Agent):
    def __init__(self, model, name, price, quality, capacity):
        super().__init__(model); self.name=name; self.price=price; self.quality=quality; self.capacity=capacity; self.sales=0; self.revenue=0.0
    def reset(self): self.sales=0; self.revenue=0.0

class Customer(mesa.Agent):
    def __init__(self, model, budget, quality_weight):
        super().__init__(model); self.budget=budget; self.quality_weight=quality_weight
    def choose(self, providers):
        eligible=[p for p in providers if p.price<=self.budget and p.sales<p.capacity]
        if not eligible: return None
        return max(eligible, key=lambda p:(self.quality_weight*p.quality-p.price, -p.price, p.name))

class MarketModel(mesa.Model):
    def __init__(self, seed=17, days=12):
        super().__init__(seed=seed); self.days=days
        self.providers=[Provider(self,"value",7.0,0.65,22),Provider(self,"premium",11.0,0.92,16)]
        self.customers=[Customer(self,self.random.uniform(6,14),self.random.uniform(8,18)) for _ in range(40)]
        self.history=[]
    def step(self):
        for p in self.providers: p.reset()
        market_factor=self.random.uniform(0.78,1.18)
        active=self.random.sample(self.customers, k=min(len(self.customers),max(1,int(len(self.customers)*market_factor))))
        self.random.shuffle(active)
        missed=0
        for c in active:
            pick=c.choose(self.providers)
            if pick is None: missed+=1
            else: pick.sales+=1; pick.revenue+=pick.price
        self.history.append({"day":len(self.history)+1,"market_factor":round(market_factor,6),"missed":missed,"providers":[{"name":p.name,"sales":p.sales,"revenue":round(p.revenue,2),"utilization":round(p.sales/p.capacity,4)} for p in self.providers]})

def run(seed:int, output:Path):
    started=time.perf_counter()
    wealth=WealthModel(seed=seed)
    for _ in range(10): wealth.step()
    market=MarketModel(seed=seed)
    for _ in range(market.days): market.step()
    totals={p.name:{"sales":sum(d["providers"][i]["sales"] for d in market.history),"revenue":round(sum(d["providers"][i]["revenue"] for d in market.history),2)} for i,p in enumerate(market.providers)}
    result={"schema_version":1,"simulator":{"id":"mesa","version":mesa.__version__},"scenario_id":"synthetic-two-provider-market","seed":seed,"start_state":{"customers":40,"providers":2,"days":12},"end_state":{"provider_totals":totals,"wealth_distribution":sorted(a.wealth for a in wealth.agents)},"simulated_revenue":round(sum(v["revenue"] for v in totals.values()),2),"simulated_costs":None,"simulated_profit_loss":None,"resource_utilization":{"daily":market.history},"status":"success","execution_time_seconds":round(time.perf_counter()-started,6),"limitations":["synthetic demand","no costs","official-style Boltzmann wealth example plus minimal custom market"]}
    output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n"); print(json.dumps(result,sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--seed",type=int,default=17); p.add_argument("--output",type=Path,required=True); a=p.parse_args(); run(a.seed,a.output)

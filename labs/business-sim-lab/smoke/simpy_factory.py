from __future__ import annotations
import argparse, csv, json, random, statistics, time
from pathlib import Path
import simpy

def simulate(policy:str, seed:int, horizon:float=120.0):
    rng=random.Random(seed); env=simpy.Environment(); slots=simpy.Resource(env,capacity=2 if policy=="throughput" else 1)
    metrics={"arrived":0,"completed":0,"rejected":0,"waits":[],"busy":0.0,"jobs":[]}
    budget=210.0 if policy=="throughput" else 150.0
    def job(jid,arrived,duration,cost):
        if cost>budget-metrics["busy"]:
            metrics["rejected"]+=1; metrics["jobs"].append({"id":jid,"status":"rejected","arrival":arrived}); return
        with slots.request() as req:
            yield req; start=env.now; metrics["waits"].append(start-arrived)
            yield env.timeout(duration); metrics["busy"]+=duration*cost; metrics["completed"]+=1
            metrics["jobs"].append({"id":jid,"status":"completed","arrival":round(arrived,3),"start":round(start,3),"end":round(env.now,3),"duration":round(duration,3)})
    def arrivals():
        jid=0
        while True:
            yield env.timeout(rng.expovariate(0.22)); jid+=1
            if env.now>horizon: break
            metrics["arrived"]+=1; duration=rng.uniform(3,12); cost=rng.uniform(.7,1.3); env.process(job(jid,env.now,duration,cost))
    env.process(arrivals()); env.run(until=horizon+50)
    util=sum(j["duration"] for j in metrics["jobs"] if j["status"]=="completed")/(slots.capacity*(horizon+50))
    return {"policy":policy,"arrived":metrics["arrived"],"completed":metrics["completed"],"rejected":metrics["rejected"],"mean_queue_delay":round(statistics.mean(metrics["waits"]),4) if metrics["waits"] else 0,"max_queue_delay":round(max(metrics["waits"],default=0),4),"slot_utilization":round(util,4),"budget_units_used":round(metrics["busy"],4),"jobs":metrics["jobs"]}

def main(seed:int,out_json:Path,out_csv:Path):
    started=time.perf_counter(); policies=[simulate("conservative",seed),simulate("throughput",seed)]
    result={"schema_version":1,"simulator":{"id":"simpy","version":simpy.__version__},"scenario_id":"factory-capacity-policies","seed":seed,"start_state":{"horizon":120,"policy_count":2},"end_state":{"policies":[{k:v for k,v in x.items() if k!="jobs"} for x in policies]},"simulated_revenue":None,"simulated_costs":None,"simulated_profit_loss":None,"resource_utilization":{"policies":result if False else [{"policy":x["policy"],"slot_utilization":x["slot_utilization"]} for x in policies]},"status":"success","execution_time_seconds":round(time.perf_counter()-started,6),"limitations":["simulation only","does not launch factory jobs","synthetic arrival and duration distributions"]}
    out_json.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    with out_csv.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=["policy","arrived","completed","rejected","mean_queue_delay","max_queue_delay","slot_utilization","budget_units_used"]); w.writeheader(); w.writerows([{k:v for k,v in x.items() if k!="jobs"} for x in policies])
    print(json.dumps(result,sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--seed",type=int,default=23); p.add_argument("--json",type=Path,required=True); p.add_argument("--csv",type=Path,required=True); a=p.parse_args(); main(a.seed,a.json,a.csv)

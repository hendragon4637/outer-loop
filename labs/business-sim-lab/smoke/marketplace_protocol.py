from __future__ import annotations
import argparse, json, time
from pathlib import Path
from importlib.metadata import version
from magentic_marketplace.marketplace.protocol.search.lexical_algo import lexical_rank
from magentic_marketplace.marketplace.shared.models import Business, BusinessAgentProfile

def business(id,name,description,rating,menu,amenities):
    return BusinessAgentProfile.from_business(Business(id=id,name=name,description=description,rating=rating,progenitor_customer="synthetic-customer",menu_features=menu,amenity_features=amenities,min_price_factor=.8))
def main(seed,out):
    started=time.perf_counter()
    profiles=[business("bakery","Sweet Dreams Bakery","custom cakes and pastries",4.5,{"cake":58.0,"croissant":4.0},{"delivery":True}),business("sushi","Sushi Paradise","fresh sushi and ramen",4.8,{"roll":12.0,"ramen":15.0},{"delivery":True}),business("cafe","Dream Coffee","coffee and light breakfast",4.2,{"latte":5.0},{"wifi":True})]
    queries=["birthday cake bakery","fresh sushi","wifi coffee"]
    rankings={q:[x.id for x in lexical_rank(q,profiles,index_amenities=True)] for q in queries}
    result={"schema_version":1,"simulator":{"id":"magentic-marketplace","version":version("magentic-marketplace")},"scenario_id":"provider-free-lexical-discovery","seed":seed,"start_state":{"businesses":3,"queries":queries},"end_state":{"rankings":rankings},"simulated_revenue":None,"simulated_costs":None,"simulated_profit_loss":None,"resource_utilization":None,"status":"success","execution_time_seconds":round(time.perf_counter()-started,6),"limitations":["protocol-only provider-free test","no LLM negotiation","no PostgreSQL service","no transaction execution"]}
    out.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n"); print(json.dumps(result,sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--seed",type=int,default=31); p.add_argument("--output",type=Path,required=True); a=p.parse_args(); main(a.seed,a.output)

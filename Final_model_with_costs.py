from scipy.stats import poisson
import pandas as pd

def run_metric_model_final_costs(df_data):
#------------------------------------------------------------------
#1. INITIALIZATION
#-------------------------------------------------------------------

#Load required libraries
    results = {}

#Initialize model parameters

    # ---------------------------------------------------
    # SETTINGS: choose the scenario and the budget here
    # ---------------------------------------------------
    # scenario:
    #   "current"     : real data, current stock levels, no optimization
    #   "optimize"    : real data, start from the starting values (Appendix D);
    #                   the budget C must be at least the costs of the starting values
    #   "sensitivity" : real data, start from zero stock (no starting values),
    #                   so budgets below the costs of the starting values can be tested
    #   "toy"         : toy data, start from zero stock
    scenario = "sensitivity"

    # network:
    #   "current"     : VSM depot + virtual hub NL + VUSA (current situation and Situation 1)
    #   "situation2"  : VSM depot + hubs NL, UK, UAE + VUSA (Situation 2)
    network = "situation2"

    #budget constraint
    C = 27000  # Annual budget for optimized scenarios; not enforced for "current"

    if network not in ("current", "situation2"):
        raise ValueError("network must be 'current' or 'situation2'")
    if scenario not in ("optimize", "current", "toy", "sensitivity"):
        raise ValueError(
            "scenario must be 'optimize', 'current', 'toy' or 'sensitivity'"
        )
    OPTIMIZING = ("optimize", "toy", "sensitivity")

#-------------------------------------------------------------------
#2. LOAD INPUT DATA
#-------------------------------------------------------------------

#Read spare part master data:
    cost_df = df_data["Total inventory costs"]

#Load right sheet:
    demand_df = df_data["Total inventory costs"]

#demand fractions for locations j (Table 5.1 and Section 5.3.1)
    if network == "current":
        f_j = {
            0: 1,               #this is VSM
            1: 0.2009,          #virtual hub in Rijssen serves all customers outside North America
            2: 0.7991,          #this is VUSA
            3: 0,               #no regional hub in UK
            4: 0                #no regional hub in UAE
        }
    else:
        f_j = {
            0: 1,               #this is VSM
            1: 0.1111,          #this is virtual hub in Rijssen
            2: 0.7991,          #this is VUSA
            3: 0.0556,          #this is the regional hub in UK
            4: 0.0342           #this is the regional hub in UAE
        }

    #Transportation lead time data:
    O_j = {  
        1: 0.0027, #this is virtual hub in Rijssen 
        2: 0.1342, #this is VUSA 
        3: 0.0110, #this is the regional hub in UK 
        4: 0.1342  #this is the regional hub in UAE 
    } 

    #Emergency shipment lead time data:
    E_j = {
        1: 0.0027,
        2: 0.0110,
        3: 0.0027,
        4: 0.0110
    }

    #costs of emergency shipment
    c_em = {
        1: 0, #this is virtual hub in Rijssen
        2: 198.895, #this is VUSA
        3: 118.18, #this is the regional hub in UK
        4: 447.355
    }

#-------------------------------------------------------------------
# 3. DEFINE SETS
#-------------------------------------------------------------------

#define the set of materials

    # Load EBO sheet
    part_df = df_data["Total inventory costs"]

    # Remove spaces from column names
    part_df.columns = part_df.columns.str.strip()

    # Remove empty rows (e.g. blank or formatted rows below the data in Excel)
    part_df = part_df.dropna(subset=["Material description"])

    # Use the cleaned sheet everywhere, so empty rows can never create a "nan" item
    cost_df = part_df
    demand_df = part_df

    # Define spare part set
    P = part_df["Material description"].tolist()

    # Number of occurrences of each spare part in one machine.

    # The Excel column must be named Z_i.
    if "Z_i" not in part_df.columns:

        raise ValueError("Missing required column 'Z_i' in 'Total inventory costs'.")

    z_values = pd.to_numeric(part_df["Z_i"], errors="coerce")

    if z_values.isna().any() or (z_values <= 0).any() or (z_values % 1 != 0).any():

        raise ValueError("All Z_i values must be positive whole numbers.")

    Z_i = dict(zip(P, z_values.astype(int)))

    if "Q_i0" not in part_df.columns:

        raise ValueError("Missing required column 'Q_i0' in 'Total inventory costs'.")

    q_values = pd.to_numeric(part_df["Q_i0"], errors="coerce")

    if q_values.isna().any() or (q_values <= 0).any() or (q_values % 1 != 0).any():

        raise ValueError("All Q_i0 values must be positive whole numbers.")

    Q_i0 = dict(zip(P, q_values.astype(int)))

    # Installed machines supported by each base (NOT the central depot).
    # Derived from f_j so that N_j always matches the network that is modelled:
    # current situation / Situation 1 -> {1: 47, 2: 187, 3: 0, 4: 0}
    # Situation 2                    -> {1: 26, 2: 187, 3: 13, 4: 8}
    N_total = 234
    N_j = {j: int(round(f_j[j] * N_total)) for j in (1, 2, 3, 4)}

    # Number of spare parts
    I = len(P)

#define location set:

    #define locations
    L = [0, 1, 2, 3, 4]

    #number of locations
    J = len(L)

#-------------------------------------------------------------------
#4. PREPROCESSING
#-------------------------------------------------------------------

#Assigning demand to the parts:

    #demand parameter lambda
    lambda_part = {}

    #for loop looping over all indivdual parts
    for _, row in demand_df.iterrows():

        #going over all the materials and assigning the demand to the right part
        i = row["Material description"]
        lambda_part[i] = row["# of occurances in sales data"]

    #make lambda for each part and location
    lambda_ij = {}

    #loop over all the parts
    for i in lambda_part:

        #loop over all the locations
        for j in L:

            #cacluate the demand per location and per part
            lambda_ij[(i, j)] = lambda_part[i] * f_j[j]

    # Assign urgency group to parts
    group_part = {}

    for _, row in cost_df.iterrows():
        i = row["Material description"]
        group_part[i] = row["Group (1 most urgent)"]

    def group_weight(group):
        # Criticality weights w_i^c (Table 5.4)
        if group == 1:
            return 1.0   # most critical
        elif group == 2:
            return 0.8
        elif group == 3:
            return 0.6
        elif group == 4:
            return 0.4   # least critical
        else:
            return 0.4

#Assigning costs to the parts:

    #cost parameter
    cost_part = {}

    #for loop looping over all indivdual parts
    for _, row in cost_df.iterrows():

        #going over all the materials and assigning the cost to the right part
        i = row["Material description"]
        cost_part[i] = row["Purchase price"] / row["Purchase price per"]

    #Setting lead time for the depot
    O_i0 = {}

    #loop over all the materials and retrieve the corresponding lead time
    for _, row in cost_df.iterrows():

        i = row["Material description"]
        O_i0[i] = row["Lead time depot"]

#-------------------------------------------------------------------
#5. INITIALIZE INVENTORY LEVELS + CALCULATE BACKORDERS FOR DEPOT
#-------------------------------------------------------------------

    # Starting values obtained from the convexity analysis.
    # Location indices:
    # 0 = VSM
    # 1 = Virtual hub (NL)
    # 2 = VUSA
    # 3 = UK hub
    # 4 = UAE hub

    starting_values = [
        [0, 0, 0,  0, 0],   # Item 1
        [0, 0, 1,  0, 0],   # Item 2
        [0, 0, 0,  0, 0],   # Item 3
        [0, 0, 0,  0, 0],   # Item 4
        [0, 0, 0,  0, 0],   # Item 5
        [0, 0, 0,  0, 0],   # Item 6
        [0, 0, 15, 0, 0],   # Item 7
        [0, 0, 0,  0, 0],   # Item 8
        [0, 0, 0,  0, 0],   # Item 9
        [0, 0, 5,  0, 0],   # Item 10
        [0, 0, 0,  0, 0],   # Item 11
        [0, 0, 6,  0, 0],   # Item 12
        [0, 0, 1,  0, 0],   # Item 13
        [0, 0, 6,  0, 0],   # Item 14
        [0, 0, 0,  0, 0],   # Item 15
        [0, 0, 24, 0, 0],   # Item 16
        [0, 0, 0,  0, 0],   # Item 17
        [0, 0, 0,  0, 0],   # Item 18
        [0, 0, 0,  0, 0],   # Item 19
        [0, 0, 0,  0, 0],   # Item 20
        [0, 0, 26, 0, 0],   # Item 21
        [0, 0, 22, 0, 0],   # Item 22
        [0, 0, 17, 0, 0],   # Item 23
        [0, 0, 10, 0, 0],   # Item 24
        [0, 0, 10, 0, 0],   # Item 25
        [0, 0, 9,  0, 0],   # Item 26
        [0, 0, 9,  0, 0],   # Item 27
        [0, 0, 9,  0, 0],   # Item 28
        [0, 0, 9,  0, 0],   # Item 29
        [0, 0, 8,  0, 0],   # Item 30
        [0, 0, 7,  0, 0],   # Item 31
        [0, 0, 6,  0, 0],   # Item 32
        [0, 0, 3,  0, 0],   # Item 33
        [0, 0, 2,  0, 0],   # Item 34
        [0, 0, 0,  0, 0],   # Item 35
        [0, 1, 0,  0, 2],   # Item 36
        [0, 0, 0,  0, 0],   # Item 37
        [0, 0, 0,  0, 0],   # Item 38
        [0, 0, 1,  0, 0],   # Item 39
        [0, 0, 1,  0, 0],   # Item 40
        [0, 0, 1,  0, 0],   # Item 41
        [0, 0, 0,  0, 0],   # Item 42
        [0, 0, 0,  0, 0],   # Item 43
        [0, 0, 0,  0, 0],   # Item 44
        [0, 0, 0,  0, 0],   # Item 45
        [0, 0, 4,  0, 0],   # Item 46
        [0, 0, 4,  0, 0],   # Item 47
        [0, 0, 6,  0, 0],   # Item 48
        [0, 0, 11, 0, 0],   # Item 49
        [0, 0, 13, 0, 0],   # Item 50
        [0, 0, 5,  0, 0],   # Item 51
        [0, 0, 4,  0, 0],   # Item 52
        [0, 0, 1,  0, 0],   # Item 53
        [0, 0, 3,  0, 0],   # Item 54
        [0, 0, 3,  0, 0],   # Item 55
        [0, 0, 3,  0, 0],   # Item 56
        [0, 0, 2,  0, 0],   # Item 57
        [0, 0, 2,  0, 0],   # Item 58
        [0, 0, 2,  0, 0],   # Item 59
        [0, 0, 2,  0, 0],   # Item 60
        [0, 0, 2,  0, 0],   # Item 61
        [0, 0, 1,  0, 0],   # Item 62
    ]

    # Initialize inventory levels
    #Initializing the inventory levels and setting them to zero
    depot_stock = [
        28, 17, 21, 2, 2, 9, 4, 17, 37, 55, 26,
        10, 14, 76, 22, 4, 11, 12, 19, 5, 55,
        53, 50, 60, 83, 65, 1, 4, 12, 4, 54,
        18, 24, 10, 27, 92, 101, 1, 19, 12, 18,
        83, 45, 32, 22, 127, 62, 76, 56, 5, 43,
        26, 5, 6, 12, 5, 9, 81, 10, 73, 6, 4
    ]

    base2_stock = [
        3, 3, 3, 2, 1, 20, 12, 0, 3, 7, 3,
        0, 1, 11, 8, 12, 0, 4, 0, 2, 36,
        65, 33, 60, 40, 7, 4, 8, 5, 8, 8,
        17, 8, 4, 8, 79, 6, 33, 9, 9, 9,
        7, 3, 2, 7, 5, 10, 9, 7, 5, 2,
        3, 9, 5, 17, 7, 4, 28, 12, 7, 5,
        4
    ]

    s_ij = {}

    if scenario == "current":
        if len(depot_stock) != len(P) or len(base2_stock) != len(P):
            raise ValueError(
                "Current stock lists must match the number and order of spare parts"
            )

        for idx, i in enumerate(P):
            for j in L:
                s_ij[(i, j)] = (
                    depot_stock[idx] if j == 0
                    else base2_stock[idx] if j == 2
                    else 0
                )

    elif scenario == "optimize":
        if len(starting_values) != len(P):
            raise ValueError(
                "Starting inventory rows must match the input spare parts"
            )

        for idx, i in enumerate(P):
            for j in L:
                s_ij[(i, j)] = starting_values[idx][j]

    elif scenario in ("toy", "sensitivity"):
        # No starting values: zero reorder points and zero base-stock levels.
        for i in P:
            for j in L:
                s_ij[(i, j)] = 0

#calculate the Expected Back Orders with zero stock

    #making the mu parameter which represents the demand during lead time
    mu_i0 = {}
    EBO_i0 = {}

    for i in P:
        mu_i0[i] = lambda_ij[(i, 0)] * O_i0[i]

    def ebo_exact(mu, s):
        if s == 0:
            return mu

        term1 = mu * (1 - poisson.cdf(s - 1, mu))
        term2 = s * (1 - poisson.cdf(s, mu))

        return max(0.0, term1 - term2)

    def depot_ebo(i, stock):
        return sum(ebo_exact(mu_i0[i], stock + k) for k in range(1, Q_i0[i] + 1)) / Q_i0[i]

    def depot_fill_rate(i, stock):
        # Equation (4.13): 'stock' is the reorder point s_i0. The inventory position is
        # uniform on s_i0+1, ..., s_i0+Q_i0, so s_i0 = 0 still gives a positive fill rate.
        return sum(poisson.cdf(stock + k - 1, mu_i0[i]) for k in range(1, Q_i0[i] + 1)) / Q_i0[i]

    for i in P:
        EBO_i0[i] = depot_ebo(i, s_ij[(i, 0)])

#-------------------------------------------------------------------
#6. CALCULATE PIPELINE STOCK + BACKORDERS FOR BASES
#-------------------------------------------------------------------

    # Calculate Poisson pipeline means and emergency shipment fractions.
    depot_fill_rate_fn = depot_fill_rate
    def compute_mu_ij():

        mu_ij = {}
        theta_ij = {}

        for i in P:
            mu_ij[(i, 0)] = lambda_ij[(i, 0)] * O_i0[i]
            depot_ebo_value = depot_ebo(i, s_ij[(i, 0)])

            if lambda_ij[(i, 0)] > 0:
                depot_fill_rate = depot_fill_rate_fn(i, s_ij[(i, 0)])
            else:
                depot_fill_rate = 0

            for j in L:
                if j == 0:
                    continue

                if lambda_ij[(i, 0)] == 0:
                    mu_ij[(i, j)] = 0
                    theta_ij[(i, j)] = 0
                    continue

                # Regular replenishment lead time includes expected depot waiting.
                waiting_time = depot_ebo_value / lambda_ij[(i, 0)]
                regular_lead_time = O_j[j] + waiting_time

                # Base stockout probability and emergency fraction.
                mu_regular = lambda_ij[(i, j)] * regular_lead_time
                base_stockout_prob = 1 - poisson.cdf(s_ij[(i, j)] - 1, mu_regular)
                theta_ij[(i, j)] = base_stockout_prob * depot_fill_rate

                # Split demand into regular and emergency pipelines.
                lambda_em = theta_ij[(i, j)] * lambda_ij[(i, j)]
                lambda_reg = (1 - theta_ij[(i, j)]) * lambda_ij[(i, j)]
                mu_em = lambda_em * E_j[j]
                mu_reg = lambda_reg * regular_lead_time
                mu_ij[(i, j)] = mu_em + mu_reg

        return mu_ij, theta_ij

    # Exact Poisson EBO for depot and bases.
    def compute_EBO(mu_ij):
        EBO_ij = {}

        for i in P:
            for j in L:
                EBO_ij[(i, j)] = depot_ebo(i, s_ij[(i, 0)]) if j == 0 else ebo_exact(mu_ij[(i, j)], s_ij[(i, j)])
        return EBO_ij

#-------------------------------------------------------------------
#7. CALCULATE Waiting time REDUCTION
#-------------------------------------------------------------------

    # Waiting time per demand, consistent with the objective:
    # lambda_ij * W_ij = lambda_ij * theta_ij * E_j * w_i^c + EBO_ij^w
    # 'ebo' is expected to be the criticality-weighted EBO (EBO_ij^w = w_i^c * EBO_ij).
    def waiting_time_per_demand(i, j, theta, ebo):
        demand = lambda_ij[(i, j)]

        if demand <= 0:
            return 0.0
        w_c = group_weight(group_part[i])
        return theta[(i, j)] * E_j[j] * w_c + ebo[(i, j)] / demand

    def evaluate_item_waiting_time(i, stock_levels):
        # Recalculate depot availability and all dependent base pipelines.
        depot_mu = lambda_ij[(i, 0)] * O_i0[i]
        depot_ebo_value = depot_ebo(i, stock_levels[0])
        depot_rate = lambda_ij[(i, 0)]

        if depot_rate <= 0:
            return {j: 0.0 for j in L if j != 0}

        depot_fill = depot_fill_rate(i, stock_levels[0])
        regular_lead = {j: O_j[j] + depot_ebo_value / depot_rate for j in L if j != 0}
        waiting = {}

        for j in L:
            if j == 0:
                continue

            demand = lambda_ij[(i, j)]

            if demand <= 0:
                waiting[j] = 0.0
                continue

            stockout = 1 - poisson.cdf(stock_levels[j] - 1, demand * regular_lead[j])
            theta = stockout * depot_fill
            mu = demand * ((1 - theta) * regular_lead[j] + theta * E_j[j])
            ebo = ebo_exact(mu, stock_levels[j])
            # Objective: theta_ij * E_j * w_i^c + EBO_ij^w / lambda_ij  (per unit of demand)
            w_c = group_weight(group_part[i])
            waiting[j] = theta * E_j[j] * w_c + w_c * ebo / demand

        return waiting

#-------------------------------------------------------------------
#9. OPTIMIZATION PROCEDURE
#-------------------------------------------------------------------

#Calculating the optimization of spare parts til budget is exhausted

    #define parameters for optimization
    DeltaWaitingTime = {}
    Efficiency = {}

    # Equation (4.9): annual holding costs plus annual emergency shipment costs.
    h = 0.20

    # Costs per location, consistent with the split cost formulation:
    # c_i0^tot(s_i0)       = h c_i (s_i0 + Q_i0 / 2)
    # c_ij^tot(s_i0, S_ij) = h c_i S_ij + lambda_ij theta_ij(s_i0, S_ij) c_j^em   (j = 1..J)
    def depot_cost(i, s_i0):
        return h * cost_part[i] * (s_i0 + Q_i0[i] / 2.0)

    def base_emergency_cost(i, j, s_i0, S_ij):
        depot_rate = lambda_ij[(i, 0)]
        demand = lambda_ij[(i, j)]

        if depot_rate <= 0 or demand <= 0:
            return 0.0

        regular_lead = O_j[j] + depot_ebo(i, s_i0) / depot_rate
        stockout = 1 - poisson.cdf(S_ij - 1, demand * regular_lead)
        theta = stockout * depot_fill_rate(i, s_i0)
        return demand * theta * c_em[j]

    def base_cost(i, j, s_i0, S_ij):
        return h * cost_part[i] * S_ij + base_emergency_cost(i, j, s_i0, S_ij)

    # Total costs of item i = c_i0^tot + sum over the bases of c_ij^tot (Equation 4.9).
    def item_total_cost(i, stock_levels):
        return depot_cost(i, stock_levels[0]) + sum(
            base_cost(i, j, stock_levels[0], stock_levels[j]) for j in L if j != 0
        )

    def cost_breakdown():
        depot = sum(depot_cost(i, s_ij[(i, 0)]) for i in P)
        bases = sum(h * cost_part[i] * s_ij[(i, j)] for i in P for j in L if j != 0)
        emergency = sum(
            base_emergency_cost(i, j, s_ij[(i, 0)], s_ij[(i, j)])
            for i in P for j in L if j != 0
        )
        return depot, bases, emergency

    DepotHoldingCost, BaseHoldingCost, TotalEmergencyCost = cost_breakdown()
    TotalHoldingCost = DepotHoldingCost + BaseHoldingCost
    TotalCost = TotalHoldingCost + TotalEmergencyCost

    StartingCost = TotalCost

    # With starting values the start must already fit in the budget. In the
    # sensitivity scenario (zero stock) the start may exceed the budget, because
    # the start consists mainly of emergency costs that stock additions can reduce.
    if scenario == "optimize" and TotalCost > C + 1e-8:
        raise ValueError(
            f"The budget C = EUR {C:,.2f} is lower than the costs of the starting values "
            f"(EUR {TotalCost:,.2f}). Increase C, or use scenario = 'sensitivity' for lower budgets."
        )
    if scenario == "toy" and TotalCost > C + 1e-8:
        raise ValueError(f"Starting inventory violates annual cost budget: EUR {TotalCost:,.2f} > EUR {C:,.2f}")

    # Only the modified item's emergency fraction changes when one unit is added.
    # Candidate costs may be negative: an extra stock unit can save emergency costs.
    import heapq

    heap = []
    versions = {i: 0 for i in P}
    item_order = {i: n for n, i in enumerate(P)}
    candidate_costs = {}

    def update_item_candidates(i):
        versions[i] += 1
        version = versions[i]
        current_stock = {j: s_ij[(i, j)] for j in L}
        current_wait = evaluate_item_waiting_time(i, current_stock)
        current_cost = item_total_cost(i, current_stock)

        for j in L:
            candidate_stock = current_stock.copy()
            candidate_stock[j] += 1
            candidate_wait = evaluate_item_waiting_time(i, candidate_stock)
            candidate_cost = item_total_cost(i, candidate_stock)
            marginal_cost = candidate_cost - current_cost
            candidate_costs[(i, j)] = marginal_cost

            if j == 0:
                reduction = sum(lambda_ij[(i, k)] * (current_wait[k] - candidate_wait[k]) for k in L if k != 0)
            else:
                reduction = lambda_ij[(i, j)] * (current_wait[j] - candidate_wait[j])

            DeltaWaitingTime[(i, j)] = reduction

            # A cost-saving addition with positive service benefit is prioritized.
            efficiency = (reduction / marginal_cost) if marginal_cost > 1e-12 else (float('inf') if reduction > 1e-12 else 0.0)
            Efficiency[(i, j)] = efficiency

            if reduction > 1e-12:
                heapq.heappush(heap, (-efficiency, item_order[i], j, version, i))

    if scenario in OPTIMIZING:
        for i in P:
            update_item_candidates(i)

    while heap and scenario in OPTIMIZING:
        deferred = []
        selected = None

        while heap:
            negative_eff, _, best_j, version, best_i = heapq.heappop(heap)

            if version != versions[best_i]:
                continue

            marginal_cost = candidate_costs[(best_i, best_j)]

            # Additions that do not increase the costs are always allowed (they can
            # only bring the total costs closer to the budget); other additions must
            # keep the total costs within the budget.
            if marginal_cost > 1e-12 and TotalCost + marginal_cost > C + 1e-8:
                deferred.append((negative_eff, item_order[best_i], best_j, version, best_i))
                continue

            selected = (best_i, best_j, marginal_cost)

            break

        for entry in deferred:
            heapq.heappush(heap, entry)

        if selected is None:
            break

        best_i, best_j, marginal_cost = selected
        s_ij[(best_i, best_j)] += 1
        TotalCost += marginal_cost
        update_item_candidates(best_i)

    # Reconcile floating point incremental changes against the exact constraint.
    DepotHoldingCost, BaseHoldingCost, TotalEmergencyCost = cost_breakdown()
    TotalHoldingCost = DepotHoldingCost + BaseHoldingCost
    TotalCost = TotalHoldingCost + TotalEmergencyCost

    BudgetFeasible = TotalCost <= C + 1e-6

    if scenario in ("optimize", "toy") and not BudgetFeasible:
        raise RuntimeError("Optimized allocation violates Equation (4.9).")

    if scenario == "sensitivity" and not BudgetFeasible:
        print(f"WARNING: budget EUR {C:,.2f} cannot be met; lowest reachable total costs "
              f"are EUR {TotalCost:,.2f} (starting costs with zero stock: EUR {StartingCost:,.2f}).")

    # Compute final values once, rather than after every inventory increment.
    mu_ij, theta_ij = compute_mu_ij()
    EBO_ij = compute_EBO(mu_ij)


    # Annual emergency shipment costs per location
    EmergencyCost_j = {
        j: sum(
            lambda_ij[(i, j)] * theta_ij[(i, j)] * c_em[j]
            for i in P
        )
        for j in L if j != 0
    }

    # Check against the total emergency costs
    assert abs(sum(EmergencyCost_j.values()) - TotalEmergencyCost) < 1e-6


    # Criticality-adjusted EBO for the waiting-time objective; physical EBO stays unchanged.
    WeightedEBO_ij = {(i, j): group_weight(group_part[i]) * EBO_ij[(i, j)] for i in P for j in L}

    # Keep the depot-only EBO output consistent with the FINAL optimized stock.
    EBO_i0 = {i: EBO_ij[(i, 0)] for i in P}

# ---------------------------------------------------
# FILL RATE (FINAL STATE)
# ---------------------------------------------------

    # Item-location fill rates from the final optimized pipeline and stock levels.
    # P(Poisson pipeline demand <= stock - 1) is the local immediate fill rate.
    FillRate_ij = {}

    for i in P:
        for j in L:
            FillRate_ij[(i, j)] = float(depot_fill_rate(i, s_ij[(i, 0)]) if j == 0 else poisson.cdf(s_ij[(i, j)] - 1, mu_ij[(i, j)])) if lambda_ij[(i, j)] > 0 else None

    # Demand-weighted fill rate: fraction of demand fulfilled directly from local stock.
    AverageFillRate_j = {}

    for j in L:
        total_demand_j = sum(lambda_ij[(i, j)] for i in P)

        AverageFillRate_j[j] = (
            sum(lambda_ij[(i, j)] * FillRate_ij[(i, j)] for i in P if FillRate_ij[(i, j)] is not None) / total_demand_j
            if total_demand_j > 0 else None
        )

    total_base_demand = sum(lambda_ij[(i, j)] for i in P for j in L if j != 0)

    TotalAverageFillRate = (
        sum(lambda_ij[(i, j)] * FillRate_ij[(i, j)] for i in P for j in L if j != 0 and FillRate_ij[(i, j)] is not None) / total_base_demand
        if total_base_demand > 0 else None
    )

    WaitingTime_ij = {(i, j): waiting_time_per_demand(i, j, theta_ij, WeightedEBO_ij)
                      for i in P for j in L if j != 0}

    TotalWeightedWaitingTime = sum(lambda_ij[(i, j)] * WaitingTime_ij[(i, j)]
                                   for i in P for j in L if j != 0)

    TotalBaseDemand = sum(lambda_ij[(i, j)] for i in P for j in L if j != 0)

    AverageWaitingTime = TotalWeightedWaitingTime / TotalBaseDemand if TotalBaseDemand > 0 else 0.0

    # Detailed demand-weighted waiting time (years of waiting per year of demand).
    WeightedWaitingTime_ij = {
        (i, j): lambda_ij[(i, j)] * WaitingTime_ij[(i, j)]
        for i in P for j in L if j != 0
    }

    TotalWeightedWaitingTime_j = {
        j: sum(WeightedWaitingTime_ij[(i, j)] for i in P)
        for j in L if j != 0
    }

    AverageWaitingTime_j = {
        j: (TotalWeightedWaitingTime_j[j] / sum(lambda_ij[(i, j)] for i in P)
            if sum(lambda_ij[(i, j)] for i in P) > 0 else 0.0)
        for j in L if j != 0
    }

    # System availability by base, Equation (4.3):
    # A_j = prod_i (1 - w_i^c (EBO_ij + lambda_ij theta_ij E_j) / (N_j Z_i)) ** Z_i
    SystemAvailability_j = {}

    for j, n_machines in N_j.items():
        if n_machines <= 0:
            continue  # Base not used in this network (e.g. UK/UAE in the current situation).

        availability = 1.0

        for i in P:
            w_c = group_weight(group_part[i])

            emergency_pipeline = (
                lambda_ij[(i, j)]
                * theta_ij[(i, j)]
                * E_j[j]
            )

            # Criticality weight applied to both the backorders and the emergency pipeline.
            weighted_unavailable = w_c * (EBO_ij[(i, j)] + emergency_pipeline)

            component_availability = max(
                0.0,
                1.0 - weighted_unavailable / (n_machines * Z_i[i])
            )

            availability *= component_availability ** Z_i[i]

        SystemAvailability_j[j] = availability

    TotalSystemAvailability = (
        sum(N_j[j] * SystemAvailability_j[j] for j in SystemAvailability_j)
        / sum(N_j[j] for j in SystemAvailability_j)
    )

    TotalEBO_bases = sum(
        EBO_ij[(i, j)]
        for i in P
        for j in L
        if j != 0
    )

    avg_theta = {}

    for j in L:
        if j == 0:
            continue

        avg_theta[j] = (
            sum(theta_ij[(i, j)] for i in P)
            / len(P)
        )

#-------------------------------------------------------------------
#10. CALCULATING TOTAL EBO
#-------------------------------------------------------------------

    TotalEBO = 0

    for i in P:
        for j in L:
            TotalEBO += EBO_ij[(i,j)]

    # Costs were already calculated consistently with Equation (4.9).
    # Reuse them instead of recalculating emergency costs differently.

    # ---------------------------------------------------
    # RESULTS
    # ---------------------------------------------------

    results = {
        "I": I,
        "J": J,
        "demand": lambda_part,
        "lambda_ij": lambda_ij,
        "O_j": O_j,
        "cost": cost_part,
        "s_ij": s_ij,
        "EBO_i0": EBO_i0,
        "mu_ij": mu_ij,
        "EBO_ij": EBO_ij,
        "WeightedEBO_ij": WeightedEBO_ij,
        "TotalWeightedEBO": sum(WeightedEBO_ij.values()),
        "WaitingTime_reduction": DeltaWaitingTime,  # Now demand-weighted marginal reduction
        "WeightedWaitingTime_reduction": DeltaWaitingTime,
        "WeightedWaitingTime_ij": WeightedWaitingTime_ij,
        "TotalWeightedWaitingTime_j": TotalWeightedWaitingTime_j,
        "AverageWaitingTime_j": AverageWaitingTime_j,
        "WaitingTime_ij": WaitingTime_ij,
        "TotalWeightedWaitingTime": TotalWeightedWaitingTime,
        "AverageWaitingTime": AverageWaitingTime,
        "AverageWaitingTime_days": AverageWaitingTime * 365,
        "total": TotalEBO,
        "TotalCost": TotalCost,
        "TotalHoldingCost": TotalHoldingCost,
        "DepotHoldingCost": DepotHoldingCost,
        "BaseHoldingCost": BaseHoldingCost,
        "TotalEmergencyCost": TotalEmergencyCost,
        "EmergencyCost_j": EmergencyCost_j,
        "AnnualCostBudget": C if scenario in OPTIMIZING else None,
        "StartingCost": StartingCost,
        "BudgetFeasible": BudgetFeasible if scenario in OPTIMIZING else None,
        "Scenario": scenario,
        "Network": network,
        "InventoryValue": sum(s_ij[(i, j)] * cost_part[i] for i in P for j in L),
        "Z_i": Z_i,
        "Q_i0": Q_i0,
        "N_j": N_j,
        "SystemAvailability_j": SystemAvailability_j,
        "FillRate_ij": FillRate_ij,
        "AverageFillRate_j": AverageFillRate_j,
        "TotalAverageFillRate": TotalAverageFillRate,
        "TotalSystemAvailability": TotalSystemAvailability,
        "theta_ij": theta_ij,
        "emergencycost": TotalEmergencyCost,
        "TotalEBO_bases": TotalEBO_bases,
        "emergency": avg_theta,
        "group_part": group_part,
        "weight_part": {
            i: group_weight(group_part[i])
            for i in P
        },
    }

    # Display annual costs separately without changing the calculations.
    print("\n--- ANNUAL COST BREAKDOWN ---")
    print(f"Depot holding costs:       EUR {DepotHoldingCost:,.2f}")
    print(f"Base holding costs:        EUR {BaseHoldingCost:,.2f}")
    print(f"Total inventory holding:   EUR {TotalHoldingCost:,.2f}")
    print(f"Emergency shipment costs:  EUR {TotalEmergencyCost:,.2f}")
    print(f"Total annual costs:        EUR {TotalCost:,.2f}")
    print("-----------------------------\n")

    return results
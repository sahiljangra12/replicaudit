import os
import pandas as pd
import numpy as np
import pyreadstat

# Load data
data_file = os.path.join(os.environ["PACKAGE_DIR"], "farms.csv")
df, meta = pyreadstat.read_csv(data_file)

# Prepare analysis dataset
df["log_income"] = np.log(df["income"])
df["log_land"] = np.log(df["land"])

# Save analysis dataset
analysis_file = os.path.join(os.environ["WORK_DIR"], "analysis.parquet")
df.to_parquet(analysis_file)

# Print result JSON
print("RESULT_JSON: " + json.dumps({"rows": len(df), "cols": df.shape[1]}))

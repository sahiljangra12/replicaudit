import os
import pandas as pd
import numpy as np

# Load data from the WORK_DIR
data_path = os.path.join(os.environ["WORK_DIR"], "farms.csv")
df = pd.read_csv(data_path)

# Save the analysis dataset to the WORK_DIR
analysis_path = os.path.join(os.environ["WORK_DIR"], "analysis.parquet")
df.to_parquet(analysis_path)

# Print the result JSON
print("RESULT_JSON: " + json.dumps({"rows": len(df), "cols": df.shape[1]}))

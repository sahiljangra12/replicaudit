"""What the independent implementation offers. Apart from refit.py, so that it can be listed without loading numpy."""
METHODS = {  # what is offered, and the two routes
    "ols": ("Linear regression", "statsmodels OLS/WLS", "least squares by QR in numpy"),
    "logit": ("Logistic regression", "statsmodels Logit", "Newton steps in numpy"),
    "probit": ("Probit regression", "statsmodels Probit", "Newton steps in numpy"),
    "poisson": ("Poisson regression", "statsmodels Poisson", "Newton steps in numpy"),
    "iv": ("Instrumental variables (2SLS)", "statsmodels IV2SLS", "projection formula in numpy"),
    "mean": ("Mean", "numpy", "Python fractions"), "median": ("Median", "numpy", "Python statistics"), "sd": ("Standard deviation (n - 1)", "numpy", "Python statistics"),
    "correlation": ("Pearson correlation", "SciPy", "formula in numpy"),
    "ttest": ("Two-sample t test", "SciPy", "formula in numpy"), "chi2": ("Chi-square test of independence", "SciPy", "formula in numpy"),
    "anova": ("One-way ANOVA", "SciPy", "sums of squares in numpy"),
}
MODELS = ("ols", "logit", "probit", "poisson", "iv")
VCOV = {"ols": ("conventional", "hc0", "hc1", "hc2", "hc3", "cluster"), "logit": ("conventional", "hc0", "cluster"), "probit": ("conventional", "hc0", "cluster"),
        "poisson": ("conventional", "hc0", "cluster"), "iv": ("conventional", "hc0", "hc1", "cluster")}
VCOV_NAME = {"conventional": "Conventional", "hc0": "Robust HC0", "hc1": "Robust HC1 (Stata's robust)", "hc2": "Robust HC2", "hc3": "Robust HC3", "cluster": "Clustered"}

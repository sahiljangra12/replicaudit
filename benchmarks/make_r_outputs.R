# Runs the real R estimators on the benchmark data and records what they print.
#   python benchmarks/cases.py --write-data /tmp/bench && Rscript benchmarks/make_r_outputs.R /tmp/bench benchmarks/r_outputs
a <- commandArgs(TRUE)
for (f in list.files(a[1], "[.]csv$", full.names = TRUE)) {
  d <- read.csv(f); s <- sub("[.]csv$", "", basename(f)); m <- read.table(file.path(a[1], paste0(s, ".names")), header = FALSE)[[1]]
  y <- m[1]; y2 <- m[2]; x <- m[3]; z <- m[4]; g <- m[5]; w <- m[6]; bin <- m[7]; cnt <- m[8]
  F <- function(l, ...) as.formula(paste(l, "~", paste(c(...), collapse = " + ")))
  show <- function(tag, expr) { sink(file.path(a[2], paste0(s, "_", tag, ".txt"))); print(expr); sink() }
  fit <- function(fun, form, ...) { cl <- as.call(c(as.name(fun), list(formula = form, data = as.name("d")), ...)); eval(cl) }
  show("lm", summary(fit("lm", F(y, x, z)))); show("lm2", summary(fit("lm", F(y2, x, z)))); show("lmshort", summary(fit("lm", F(y, x))))
  show("wls", summary(fit("lm", F(y, x, z), list(weights = as.name(w))))); show("logit", summary(fit("glm", F(bin, x, z), list(family = as.name("binomial")))))
  show("poisson", summary(fit("glm", F(cnt, x, z), list(family = as.name("poisson"))))); show("log", summary(fit("lm", F(paste0("log(", y, ")"), x, z))))
  show("fe", summary(fit("lm", F(y, x, z, paste0("factor(", g, ")"))))); show("sub", summary(fit("lm", F(y, x, z), list(subset = str2lang(paste0(g, " <= 10"))))))
  show("inter", summary(fit("lm", F(y, x, z, paste0(x, ":", z)))))
}

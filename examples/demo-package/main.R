# Example replication package for ReplicAudit (simulated data)
d <- read.csv("farms.csv")

cat("Table 1: yields\n")
print(summary(lm(yield_t ~ trained + rain, data = d)))

cat("Table 2: other outcomes\n")
print(summary(lm(log(income) ~ trained + rain + log(land), data = d)))
print(summary(glm(adopted ~ trained, family = binomial, data = d)))

cat("Table 3: yields by group\n")
print(summary(lm(yield_t ~ trained * female, data = d)))
print(summary(lm(yield_t ~ trained * female + rain, data = d)))

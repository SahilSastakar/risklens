# Independent check of the model metrics, in base R.
#   uv run --group train python training/compare.py   (writes data/test_scores.csv)
#   Rscript training/validate.R

d <- read.csv("data/test_scores.csv")

auc <- function(y, s) {
  # Mann-Whitney: the chance a fraud scores above a genuine payment.
  r <- rank(s)
  n1 <- sum(y == 1)
  n0 <- sum(y == 0)
  (sum(r[y == 1]) - n1 * (n1 + 1) / 2) / (n1 * n0)
}

ks <- function(y, s) {
  grid <- sort(unique(s))
  max(abs(ecdf(s[y == 1])(grid) - ecdf(s[y == 0])(grid)))
}

lines <- c(
  "Independent validation in R (test window, synthetic data)",
  sprintf("rows: %d, fraud: %d", nrow(d), sum(d$fraud)),
  ""
)
for (m in c("deployed", "champion", "scorecard")) {
  lines <- c(lines, sprintf(
    "%-10s Gini %.3f  KS %.3f  Brier %.5f",
    m, 2 * auc(d$fraud, d[[m]]) - 1, ks(d$fraud, d[[m]]), mean((d[[m]] - d$fraud)^2)
  ))
}
writeLines(lines, "evidence/model/validation-r.txt")
cat(lines, sep = "\n")

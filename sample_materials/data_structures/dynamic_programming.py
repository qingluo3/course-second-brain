"""Dynamic programming course note."""


def fibonacci(n: int) -> int:
    """Return the nth Fibonacci number using bottom-up dynamic programming."""
    if n <= 1:
        return n
    dp = [0, 1]
    for index in range(2, n + 1):
        dp.append(dp[index - 1] + dp[index - 2])
    return dp[n]


# 动态规划适合具有最优子结构和重叠子问题的算法题。
# 状态定义、状态转移方程和边界条件是动态规划的三个核心步骤。


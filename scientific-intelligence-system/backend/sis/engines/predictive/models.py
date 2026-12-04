"""Predictive models: polynomial least squares and exact Gaussian-process regression.

Scope (Phase 3, first increment): scalar-output regression on small tabular datasets with
continuous inputs, implemented on NumPy/SciPy only (ADR-0007). Every model returns a mean
and two separate standard deviations: one for the fitted mean (lack of knowledge about the
function) and one for the observation noise. Nothing here involves a language model.

Not implemented yet: categorical inputs, multi-output models, heteroscedastic noise,
symbolic regression, neural or physics-informed networks, Bayesian treatment of
hyperparameters (Phase 3/4).

Method notes
- Inputs are standardised internally, so results do not depend on the units chosen for an
  input (tested).
- Least squares: prediction intervals are the exact Student-t intervals of the normal
  linear model. They assume the model form is right, errors are independent, normal and
  of constant variance.
- Gaussian process: squared-exponential kernel with one length scale per input plus
  white noise; hyperparameters maximise the marginal likelihood (type-II maximum
  likelihood). Their own uncertainty is ignored, so intervals tend to be too narrow on
  very small datasets.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations_with_replacement

import numpy as np
from numpy.typing import NDArray
from scipy import linalg, optimize, stats

from sis.contracts import (
    PredictiveModel,
    Provenance,
    UncertaintyEstimate,
    UncertaintyKind,
    VariableRole,
    VariableSpec,
)
from sis.interfaces import PredictiveModelInterface

Array = NDArray[np.float64]

ENGINE_VERSION = "0.1.0"
GP_MAX_ROWS = 400
_RANK_TOLERANCE = 1e-10


class ModelNotFittableError(ValueError):
    """The model cannot be fitted to these data; the message says why."""


@dataclass(frozen=True)
class Distribution:
    """Predictive distribution at a set of points, in the units of the output."""

    mean: Array
    std_mean: Array  # uncertainty of the fitted mean (epistemic)
    std_noise: Array  # observation noise (aleatoric)
    dof: int | None  # Student-t degrees of freedom; None means normal quantiles

    @property
    def std_total(self) -> Array:
        return np.asarray(np.sqrt(self.std_mean**2 + self.std_noise**2), dtype=float)

    def half_width(self, level: float) -> Array:
        tail = 0.5 * (1.0 + level)
        quantile = stats.norm.ppf(tail) if self.dof is None else stats.t.ppf(tail, self.dof)
        return np.asarray(float(quantile) * self.std_total, dtype=float)


class RegressionModel(PredictiveModelInterface):
    """Shared behaviour: input checks, standardisation and the public port."""

    name: str = ""
    family: str = ""
    complexity: int = 0  # ordering used by the parsimony rule
    uncertainty_method: str = ""
    assumptions: tuple[str, ...] = ()

    def __init__(self) -> None:
        self._x_mean: Array | None = None
        self._x_scale: Array | None = None
        self._x_min: Array | None = None
        self._x_max: Array | None = None

    # -- to be provided by each model ------------------------------------------------
    def min_rows(self, n_inputs: int) -> int:
        raise NotImplementedError

    def _fit(self, z: Array, y: Array) -> None:
        raise NotImplementedError

    def _predict(self, z: Array) -> Distribution:
        raise NotImplementedError

    # -- shared ----------------------------------------------------------------------
    @property
    def is_fitted(self) -> bool:
        return self._x_mean is not None

    def fit_arrays(self, x: Array, y: Array) -> None:
        if x.ndim != 2 or y.ndim != 1 or x.shape[0] != y.shape[0]:
            raise ModelNotFittableError("inputs must be (n, d) and outputs (n,)")
        if not (np.all(np.isfinite(x)) and np.all(np.isfinite(y))):
            raise ModelNotFittableError("data contain NaN or infinite values")
        n, d = x.shape
        if n < self.min_rows(d):
            raise ModelNotFittableError(
                f"needs at least {self.min_rows(d)} rows for {d} input(s), got {n}"
            )
        scale = x.std(axis=0)
        if d and np.any(scale == 0):
            if self.complexity > 0:
                raise ModelNotFittableError("an input is constant in the fitting data")
            scale = np.where(scale == 0, 1.0, scale)  # the baseline ignores the inputs
        mean = x.mean(axis=0)
        self._fit((x - mean) / scale if d else x, y)
        self._x_mean, self._x_scale = mean, scale
        self._x_min, self._x_max = x.min(axis=0), x.max(axis=0)

    def predict_distribution(self, x: Array) -> Distribution:
        if self._x_mean is None or self._x_scale is None:
            raise RuntimeError("model is not fitted")
        if x.ndim != 2 or x.shape[1] != self._x_mean.size:
            raise ValueError(f"expected points with {self._x_mean.size} input(s)")
        return self._predict((x - self._x_mean) / self._x_scale if x.shape[1] else x)

    # -- PredictiveModelInterface ----------------------------------------------------
    @property
    def descriptor(self) -> PredictiveModel:
        n_inputs = 0 if self._x_mean is None else int(self._x_mean.size)
        return PredictiveModel(
            name=self.name, family=self.family, model_version=ENGINE_VERSION,
            input_variables=[
                VariableSpec(name=f"x{i + 1}", unit="unspecified", role=VariableRole.INPUT)
                for i in range(n_inputs)
            ],
            output_variables=[
                VariableSpec(name="y", unit="unspecified", role=VariableRole.OUTPUT)
            ],
            assumptions=list(self.assumptions),
            validity_domain="Range of each input in the fitting data.",
            provenance=Provenance(source="predictive_engine", created_by="predictive_engine",
                                  method=self.name),
        )

    def fit(self, inputs: Sequence[Sequence[float]], outputs: Sequence[float]) -> None:
        self.fit_arrays(np.asarray(inputs, dtype=float), np.asarray(outputs, dtype=float))

    def predict(
        self, inputs: Sequence[Sequence[float]]
    ) -> tuple[list[float], list[UncertaintyEstimate] | None]:
        dist = self.predict_distribution(np.asarray(inputs, dtype=float))
        half = dist.half_width(0.95)
        estimates = [
            UncertaintyEstimate(
                kind=UncertaintyKind.MODEL, method=self.uncertainty_method,
                std=float(s), interval_lower=float(m - h), interval_upper=float(m + h),
                interval_level=0.95,
            )
            for m, s, h in zip(dist.mean, dist.std_total, half, strict=True)
        ]
        return [float(m) for m in dist.mean], estimates

    def in_validity_domain(self, inputs: Sequence[float]) -> bool:
        if self._x_min is None or self._x_max is None:
            return False
        point = np.asarray(inputs, dtype=float)
        return bool(np.all(point >= self._x_min) and np.all(point <= self._x_max))


class PolynomialRegression(RegressionModel):
    """Ordinary least squares on polynomial features of the standardised inputs.

    degree 0 is the mean of the output (the baseline every model must beat), degree 1 is
    multivariable linear regression, degree 2 adds squares and pairwise products.
    """

    family = "linear_regression"
    uncertainty_method = "ols_prediction_interval_student_t"

    def __init__(self, degree: int) -> None:
        super().__init__()
        if degree not in (0, 1, 2):
            raise ValueError("degree must be 0, 1 or 2")
        self.degree = degree
        self.complexity = degree
        self.name = ("mean_baseline", "linear", "quadratic")[degree]
        self.assumptions = (
            ("The output does not depend on the inputs.",) if degree == 0 else (
                "The output is a polynomial of degree "
                f"{degree} in the inputs over the fitted range.",
            )
        ) + (
            "Errors are independent, normally distributed and of constant variance.",
        )
        self.coefficients: Array | None = None
        self.residual_std: float | None = None
        self._xtx_inv: Array | None = None
        self._dof = 0

    def n_parameters(self, n_inputs: int) -> int:
        if self.degree == 0:
            return 1
        if self.degree == 1:
            return 1 + n_inputs
        return 1 + n_inputs + n_inputs * (n_inputs + 1) // 2

    def min_rows(self, n_inputs: int) -> int:
        return self.n_parameters(n_inputs) + 3  # at least 3 residual degrees of freedom

    def _features(self, z: Array) -> Array:
        columns = [np.ones(z.shape[0])]
        if self.degree >= 1:
            columns.extend(z[:, j] for j in range(z.shape[1]))
        if self.degree == 2:
            columns.extend(
                z[:, i] * z[:, j]
                for i, j in combinations_with_replacement(range(z.shape[1]), 2)
            )
        return np.column_stack(columns)

    def _fit(self, z: Array, y: Array) -> None:
        design = self._features(z)
        n, p = design.shape
        singular = linalg.svdvals(design)
        if singular[-1] < _RANK_TOLERANCE * singular[0]:
            raise ModelNotFittableError(
                "inputs are collinear (or too few distinct values): the coefficients are "
                "not identifiable"
            )
        coefficients, *_ = linalg.lstsq(design, y)
        residuals = y - design @ coefficients
        self._dof = n - p
        self.coefficients = np.asarray(coefficients, dtype=float)
        self.residual_std = float(np.sqrt(float(residuals @ residuals) / self._dof))
        self._xtx_inv = np.asarray(linalg.inv(design.T @ design), dtype=float)

    def _predict(self, z: Array) -> Distribution:
        assert self.coefficients is not None and self._xtx_inv is not None
        assert self.residual_std is not None
        design = self._features(z)
        leverage = np.einsum("ij,jk,ik->i", design, self._xtx_inv, design)
        return Distribution(
            mean=design @ self.coefficients,
            std_mean=self.residual_std * np.sqrt(np.maximum(leverage, 0.0)),
            std_noise=np.full(z.shape[0], self.residual_std),
            dof=self._dof,
        )


class GaussianProcessRegression(RegressionModel):
    """Exact GP regression, squared-exponential ARD kernel plus white noise."""

    name = "gaussian_process"
    family = "gaussian_process"
    complexity = 3
    uncertainty_method = "gp_posterior_predictive_normal"
    assumptions = (
        "The output is a smooth (infinitely differentiable) function of the inputs plus "
        "independent normal noise of constant variance.",
        "Kernel hyperparameters are point estimates (maximum marginal likelihood); their "
        "uncertainty is not propagated.",
    )

    # Bounds in standardised units: length scales, signal std, noise std.
    _LENGTH = (0.05, 50.0)
    _SIGNAL = (0.05, 20.0)
    _NOISE = (1e-3, 3.0)

    def __init__(self, seed: int = 0, restarts: int = 3) -> None:
        super().__init__()
        self.seed = seed
        self.restarts = restarts
        self.length_scales: Array | None = None  # in standardised input units
        self.signal_std: float | None = None  # in output units
        self.noise_std: float | None = None  # in output units
        self.log_marginal_likelihood: float | None = None
        self._z: Array | None = None
        self._chol: Array | None = None
        self._alpha: Array | None = None
        self._y_mean = 0.0
        self._y_scale = 1.0
        self._theta: Array | None = None

    def min_rows(self, n_inputs: int) -> int:
        return max(8, n_inputs + 5)

    @staticmethod
    def _sq_diffs(a: Array, b: Array) -> Array:
        return np.asarray((a[:, None, :] - b[None, :, :]) ** 2, dtype=float)  # (na, nb, d)

    @staticmethod
    def negative_log_marginal_likelihood(
        theta: Array, sq: Array, t: Array
    ) -> tuple[float, Array]:
        """Value and analytic gradient with respect to the log-hyperparameters."""
        n, d = t.size, sq.shape[2]
        length, signal, noise = np.exp(theta[:d]), np.exp(theta[d]), np.exp(theta[d + 1])
        scaled = sq / length**2
        kernel = signal**2 * np.exp(-0.5 * scaled.sum(axis=2))
        try:
            chol = linalg.cholesky(kernel + noise**2 * np.eye(n), lower=True)
        except linalg.LinAlgError:
            return 1e25, np.zeros_like(theta)
        alpha = linalg.cho_solve((chol, True), t)
        value = 0.5 * float(t @ alpha) + float(np.log(np.diag(chol)).sum())
        value += 0.5 * n * np.log(2.0 * np.pi)
        inner = linalg.cho_solve((chol, True), np.eye(n)) - np.outer(alpha, alpha)
        gradient = np.empty_like(theta)
        for j in range(d):
            gradient[j] = 0.5 * float(np.sum(inner * kernel * scaled[:, :, j]))
        gradient[d] = float(np.sum(inner * kernel))
        gradient[d + 1] = noise**2 * float(np.trace(inner))
        return value, gradient

    def _fit(self, z: Array, y: Array) -> None:
        n, d = z.shape
        if n > GP_MAX_ROWS:
            raise ModelNotFittableError(
                f"exact Gaussian-process regression is limited to {GP_MAX_ROWS} rows here "
                f"(cost grows with the cube of the row count); got {n}"
            )
        y_scale = float(y.std())
        if y_scale == 0:
            raise ModelNotFittableError("the output is constant in the fitting data")
        t = (y - y.mean()) / y_scale
        sq = self._sq_diffs(z, z)
        bounds = [tuple(np.log(self._LENGTH))] * d + [
            tuple(np.log(self._SIGNAL)), tuple(np.log(self._NOISE)),
        ]
        rng = np.random.default_rng(self.seed)
        starts = [np.concatenate([np.zeros(d), [0.0, np.log(0.1)]])]
        starts.extend(
            np.array([rng.uniform(low, high) for low, high in bounds])
            for _ in range(max(self.restarts - 1, 0))
        )

        def objective(theta: Array) -> tuple[float, Array]:
            return self.negative_log_marginal_likelihood(theta, sq, t)

        best_value, best_theta = np.inf, starts[0]
        for start in starts:
            result = optimize.minimize(objective, start, jac=True, method="L-BFGS-B",
                                       bounds=bounds)
            if np.isfinite(result.fun) and result.fun < best_value:
                best_value, best_theta = float(result.fun), np.asarray(result.x, dtype=float)
        if not np.isfinite(best_value) or best_value >= 1e25:
            raise ModelNotFittableError("hyperparameter optimisation failed (singular kernel)")

        length, signal, noise = np.exp(best_theta[:d]), np.exp(best_theta[d]), np.exp(
            best_theta[d + 1]
        )
        kernel = signal**2 * np.exp(-0.5 * (sq / length**2).sum(axis=2))
        self._chol = linalg.cholesky(kernel + noise**2 * np.eye(n), lower=True)
        self._alpha = linalg.cho_solve((self._chol, True), t)
        self._z, self._theta = z, best_theta
        self._y_mean, self._y_scale = float(y.mean()), y_scale
        self.length_scales = np.asarray(length, dtype=float)
        self.signal_std = float(signal * y_scale)
        self.noise_std = float(noise * y_scale)
        self.log_marginal_likelihood = -best_value

    def at_bounds(self) -> list[str]:
        """Names of hyperparameters that ended on a bound (the fit is then suspect)."""
        if self._theta is None:
            return []
        d = self._theta.size - 2
        names = [f"length_scale[{j + 1}]" for j in range(d)] + ["signal_std", "noise_std"]
        limits = [self._LENGTH] * d + [self._SIGNAL, self._NOISE]
        return [
            name for name, value, (low, high) in zip(names, np.exp(self._theta), limits,
                                                     strict=True)
            if np.isclose(value, low, rtol=1e-3) or np.isclose(value, high, rtol=1e-3)
        ]

    def _predict(self, z: Array) -> Distribution:
        assert self._z is not None and self._chol is not None and self._alpha is not None
        assert self._theta is not None
        d = z.shape[1]
        length, signal, noise = (
            np.exp(self._theta[:d]), np.exp(self._theta[d]), np.exp(self._theta[d + 1])
        )
        cross = signal**2 * np.exp(-0.5 * (self._sq_diffs(z, self._z) / length**2).sum(axis=2))
        solved = linalg.solve_triangular(self._chol, cross.T, lower=True)
        variance = np.maximum(signal**2 - np.sum(solved**2, axis=0), 0.0)
        return Distribution(
            mean=self._y_mean + self._y_scale * (cross @ self._alpha),
            std_mean=self._y_scale * np.sqrt(variance),
            std_noise=np.full(z.shape[0], self._y_scale * noise),
            dof=None,
        )


MODEL_NAMES: tuple[str, ...] = ("mean_baseline", "linear", "quadratic", "gaussian_process")

MODEL_DESCRIPTIONS: dict[str, str] = {
    "mean_baseline": "Mean of the output; ignores the inputs. Reference for every other model.",
    "linear": "Multivariable linear regression (ordinary least squares).",
    "quadratic": "Second-degree polynomial with pairwise products (ordinary least squares).",
    "gaussian_process": "Gaussian process, squared-exponential kernel with one length scale "
                        f"per input and white noise. At most {GP_MAX_ROWS} rows.",
}


def make_model(name: str, seed: int) -> RegressionModel:
    if name == "gaussian_process":
        return GaussianProcessRegression(seed=seed)
    if name in ("mean_baseline", "linear", "quadratic"):
        return PolynomialRegression(("mean_baseline", "linear", "quadratic").index(name))
    raise ValueError(f"unknown model '{name}'; available: {list(MODEL_NAMES)}")

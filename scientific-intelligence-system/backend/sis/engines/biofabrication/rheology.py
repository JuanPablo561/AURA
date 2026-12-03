"""Rheology and Material Intelligence Engine — steady-shear constitutive models.

Scope (Phase 0): generalised-Newtonian models fitted to steady flow curves
(apparent viscosity vs. shear rate), with goodness of fit, parameter standard errors and
information-criterion model comparison. All inputs are SI (use ``mathematical.units``).

Not implemented yet: viscoelastic models (Maxwell, Kelvin-Voigt) — they need oscillatory
or transient data and are scheduled for Phase 4.

Method notes
- Residuals are taken in log-viscosity, the usual choice for data spanning decades.
  This assumes roughly constant *relative* measurement error.
- Standard errors come from the linearised covariance  s^2 (J^T J)^-1  at the optimum.
  They are local, assume the model is correct, and understate uncertainty when parameters
  are correlated or sit on a bound. They are model-parameter uncertainty only.
- Ranking uses AICc. The best-ranked model is the best *of the candidates, for these data,
  in this shear-rate range*. It is not evidence that the model holds outside that range.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from pydantic import Field
from scipy.optimize import least_squares

from sis.contracts import SISModel

Array = NDArray[np.float64]

_TINY = 1e-12
# Residuals below this relative level are numerical noise, not evidence for a richer model.
_LOG_RESIDUAL_FLOOR = 1e-10


@dataclass(frozen=True)
class ConstitutiveModel:
    name: str
    param_names: tuple[str, ...]
    param_units: tuple[str, ...]
    viscosity: Callable[..., Array]
    guess: Callable[[Array, Array], list[float]]
    lower: tuple[float, ...]
    upper: tuple[float, ...]
    validity: str


def _loglog_slope(gdot: Array, eta: Array) -> tuple[float, float]:
    slope, intercept = np.polyfit(np.log(gdot), np.log(eta), 1)
    return float(slope), float(intercept)


def _guess_power_law(gdot: Array, eta: Array) -> list[float]:
    slope, intercept = _loglog_slope(gdot, eta)
    return [float(np.exp(intercept)), float(np.clip(slope + 1.0, 0.05, 2.5))]


def _guess_hb(gdot: Array, eta: Array) -> list[float]:
    k, n = _guess_power_law(gdot, eta)
    return [0.5 * float(np.min(eta * gdot)), k, n]


def _guess_plateaus(gdot: Array, eta: Array) -> list[float]:
    order = np.argsort(gdot)
    eta0 = float(eta[order][0]) * 1.2
    eta_inf = float(eta[order][-1]) * 0.5
    lam = 1.0 / float(np.exp(np.mean(np.log(gdot))))
    return [eta0, eta_inf, lam]


MODELS: dict[str, ConstitutiveModel] = {
    m.name: m
    for m in (
        ConstitutiveModel(
            "newtonian", ("mu",), ("Pa*s",),
            lambda g, mu: np.full_like(g, mu),
            lambda g, e: [float(np.exp(np.mean(np.log(e))))],
            (_TINY,), (np.inf,),
            "Constant viscosity; no shear-rate dependence.",
        ),
        ConstitutiveModel(
            "power_law", ("K", "n"), ("Pa*s^n", "dimensionless"),
            lambda g, k, n: k * g ** (n - 1.0),
            _guess_power_law,
            (_TINY, 0.01), (np.inf, 3.0),
            "No Newtonian plateaus and no yield stress; only within the fitted shear-rate range.",
        ),
        ConstitutiveModel(
            "bingham", ("tau_0", "mu_p"), ("Pa", "Pa*s"),
            lambda g, t0, mu: t0 / g + mu,
            lambda g, e: [0.5 * float(np.min(e * g)), float(np.min(e))],
            (0.0, _TINY), (np.inf, np.inf),
            "Yield stress with constant plastic viscosity above yield.",
        ),
        ConstitutiveModel(
            "herschel_bulkley", ("tau_0", "K", "n"), ("Pa", "Pa*s^n", "dimensionless"),
            lambda g, t0, k, n: t0 / g + k * g ** (n - 1.0),
            _guess_hb,
            (0.0, _TINY, 0.01), (np.inf, np.inf, 3.0),
            "Yield stress plus power-law flow; tau_0 is poorly constrained without low-rate data.",
        ),
        ConstitutiveModel(
            "cross", ("eta_0", "eta_inf", "lambda", "m"), ("Pa*s", "Pa*s", "s", "dimensionless"),
            lambda g, e0, ei, lam, m: ei + (e0 - ei) / (1.0 + (lam * g) ** m),
            lambda g, e: [*_guess_plateaus(g, e), 1.0],
            (_TINY, 0.0, _TINY, 0.05), (np.inf, np.inf, np.inf, 5.0),
            "Needs data reaching the low- and high-shear plateaus to identify eta_0 and eta_inf.",
        ),
        ConstitutiveModel(
            "carreau_yasuda", ("eta_0", "eta_inf", "lambda", "a", "n"),
            ("Pa*s", "Pa*s", "s", "dimensionless", "dimensionless"),
            lambda g, e0, ei, lam, a, n: ei + (e0 - ei) * (1.0 + (lam * g) ** a) ** ((n - 1.0) / a),
            lambda g, e: [*_guess_plateaus(g, e), 2.0, 0.5],
            (_TINY, 0.0, _TINY, 0.1, 0.01), (np.inf, np.inf, np.inf, 10.0, 3.0),
            "Five parameters: needs many points across both plateaus and the transition.",
        ),
    )
}


class FittedParameter(SISModel):
    name: str
    value: float
    unit: str
    std_error: float | None = Field(
        description="Linearised standard error; None when not identifiable from the data."
    )


class ModelFit(SISModel):
    model: str
    fitted: bool
    reason_not_fitted: str | None = None
    parameters: list[FittedParameter] = Field(default_factory=list)
    n_points: int
    rss_log: float | None = None
    rmse_log: float | None = Field(default=None, description="RMSE of ln(viscosity) residuals.")
    r2_log: float | None = None
    aicc: float | None = None
    delta_aicc: float | None = None
    validity: str = ""
    warnings: list[str] = Field(default_factory=list)


class FlowCurveDescription(SISModel):
    shear_rate_min: float
    shear_rate_max: float
    decades_covered: float
    local_slope_min: float = Field(description="min of d ln(eta) / d ln(shear rate)")
    local_slope_max: float
    behaviour: str


class RheologyComparison(SISModel):
    engine: str = "rheology"
    engine_version: str = "0.1.0"
    residual_space: str = "ln(apparent viscosity)"
    description: FlowCurveDescription
    fits: list[ModelFit]
    best_model: str | None
    statistically_indistinguishable: list[str] = Field(
        description="Models within delta AICc < 2 of the best one."
    )
    selection_note: str
    uncertainty_kind: str = "model (parameter) uncertainty, linearised; not predictive intervals"


class RheologyInputError(ValueError):
    pass


def validate_flow_curve(shear_rate: Sequence[float], viscosity: Sequence[float]) -> tuple[
    Array, Array
]:
    gdot = np.asarray(shear_rate, dtype=float)
    eta = np.asarray(viscosity, dtype=float)
    if gdot.ndim != 1 or gdot.shape != eta.shape:
        raise RheologyInputError("shear_rate and viscosity must be 1-D arrays of equal length")
    if gdot.size < 4:
        raise RheologyInputError("at least 4 data points are required")
    if not (np.all(np.isfinite(gdot)) and np.all(np.isfinite(eta))):
        raise RheologyInputError("data contain NaN or infinite values")
    if np.any(gdot <= 0) or np.any(eta <= 0):
        raise RheologyInputError("shear rates and viscosities must be strictly positive")
    if np.unique(gdot).size < 3:
        raise RheologyInputError("at least 3 distinct shear rates are required")
    order = np.argsort(gdot)
    return gdot[order], eta[order]


def describe_flow_curve(gdot: Array, eta: Array) -> FlowCurveDescription:
    unique, inverse = np.unique(gdot, return_inverse=True)
    mean_log_eta = np.array([np.mean(np.log(eta[inverse == i])) for i in range(unique.size)])
    slopes = np.gradient(mean_log_eta, np.log(unique))
    lo, hi = float(np.min(slopes)), float(np.max(slopes))
    if lo < -0.1 and hi > 0.1:
        behaviour = "non-monotonic (both shear-thinning and shear-thickening regions)"
    elif lo < -0.1:
        behaviour = "shear-thinning (pseudoplastic)"
    elif hi > 0.1:
        behaviour = "shear-thickening (dilatant)"
    else:
        behaviour = "approximately Newtonian over this range"
    return FlowCurveDescription(
        shear_rate_min=float(unique[0]),
        shear_rate_max=float(unique[-1]),
        decades_covered=float(np.log10(unique[-1] / unique[0])),
        local_slope_min=lo,
        local_slope_max=hi,
        behaviour=behaviour + " — descriptive label from local slopes; sensitive to noise",
    )


def fit_model(model: ConstitutiveModel, gdot: Array, eta: Array) -> ModelFit:
    n, k = gdot.size, len(model.param_names)
    if n < k + 3:
        return ModelFit(
            model=model.name, fitted=False, n_points=n, validity=model.validity,
            reason_not_fitted=f"needs at least {k + 3} points for {k} parameters, got {n}",
        )
    log_eta = np.log(eta)
    lower, upper = np.array(model.lower), np.array(model.upper)

    def residuals(params: Array) -> Array:
        with np.errstate(all="ignore"):
            res = np.log(model.viscosity(gdot, *params)) - log_eta
        return np.asarray(np.where(np.isfinite(res), res, 1e6), dtype=float)

    x0 = np.clip(np.array(model.guess(gdot, eta), dtype=float), lower + _TINY, upper)
    try:
        solution = least_squares(residuals, x0, bounds=(lower, upper), x_scale="jac")
    except Exception as exc:  # report, never hide, optimiser failures
        return ModelFit(
            model=model.name, fitted=False, n_points=n, validity=model.validity,
            reason_not_fitted=f"optimiser error: {exc}",
        )
    if not solution.success:
        return ModelFit(
            model=model.name, fitted=False, n_points=n, validity=model.validity,
            reason_not_fitted=f"optimiser did not converge: {solution.message}",
        )

    params = solution.x
    rss = float(np.sum(solution.fun**2))
    tss = float(np.sum((log_eta - log_eta.mean()) ** 2))
    warnings: list[str] = []

    std_errors: list[float | None] = [None] * k
    jtj = solution.jac.T @ solution.jac
    if np.all(np.isfinite(jtj)) and np.linalg.cond(jtj) < 1e12:
        cov = np.linalg.inv(jtj) * rss / (n - k)
        std_errors = [float(np.sqrt(max(v, 0.0))) for v in np.diag(cov)]
    else:
        warnings.append("parameters are not jointly identifiable from these data (singular fit)")

    min_stress = float(np.min(eta * gdot))
    for index, name in enumerate(model.param_names):
        value, se = float(params[index]), std_errors[index]
        if name == "tau_0" and value < 1e-3 * min_stress:
            # A yield stress orders of magnitude below the measured stresses is numerical,
            # not physical evidence that the material yields.
            warnings.append(
                f"tau_0 ({value:.3g} Pa) is negligible against the lowest measured shear stress "
                f"({min_stress:.3g} Pa): these data do not support a yield stress"
            )
        at_lower = np.isclose(value, lower[index], rtol=1e-6, atol=1e-9)
        at_upper = np.isfinite(upper[index]) and np.isclose(value, upper[index], rtol=1e-6)
        if at_lower or at_upper:
            warnings.append(f"{name} is at a bound; its standard error is not meaningful")
        elif se is not None and value != 0 and se / abs(value) > 0.5:
            warnings.append(f"{name} is weakly identified (relative standard error > 50%)")

    k_total = k + 1  # plus residual variance
    rss_floored = max(rss, n * _LOG_RESIDUAL_FLOOR**2)
    aicc = (
        n * np.log(rss_floored / n)
        + 2 * k_total
        + 2 * k_total * (k_total + 1) / (n - k_total - 1)
    )

    return ModelFit(
        model=model.name,
        fitted=True,
        n_points=n,
        parameters=[
            FittedParameter(name=nm, value=float(v), unit=u, std_error=se)
            for nm, v, u, se in zip(
                model.param_names, params, model.param_units, std_errors, strict=True
            )
        ],
        rss_log=rss,
        rmse_log=float(np.sqrt(rss / n)),
        r2_log=1.0 - rss / tss if tss > 0 else None,
        aicc=float(aicc),
        validity=model.validity,
        warnings=warnings,
    )


def compare_models(
    shear_rate: Sequence[float],
    viscosity: Sequence[float],
    models: Sequence[str] | None = None,
) -> RheologyComparison:
    """Fit candidate models to a steady flow curve (SI units) and rank them by AICc."""
    gdot, eta = validate_flow_curve(shear_rate, viscosity)
    names = list(models) if models else list(MODELS)
    unknown = [name for name in names if name not in MODELS]
    if unknown:
        raise RheologyInputError(f"unknown model(s): {unknown}; available: {list(MODELS)}")

    description = describe_flow_curve(gdot, eta)
    fits = [fit_model(MODELS[name], gdot, eta) for name in names]
    if description.decades_covered < 1.0:
        for fit in fits:
            fit.warnings.append("data cover less than one decade of shear rate")

    ranked = sorted((f for f in fits if f.fitted and f.aicc is not None), key=lambda f: f.aicc or 0)
    best = ranked[0] if ranked else None
    if best is not None and best.aicc is not None:
        for fit in ranked:
            fit.delta_aicc = (fit.aicc or 0.0) - best.aicc
    close = [f.model for f in ranked[1:] if f.delta_aicc is not None and f.delta_aicc < 2.0]

    return RheologyComparison(
        description=description,
        fits=fits,
        best_model=best.model if best else None,
        statistically_indistinguishable=close,
        selection_note=(
            "Lowest AICc among the candidate models for these data and this shear-rate range "
            f"({description.shear_rate_min:.3g}-{description.shear_rate_max:.3g} 1/s). "
            "This does not show the model is physically correct or valid outside that range; "
            "models within delta AICc < 2 cannot be told apart with these data."
            if best
            else "No candidate model could be fitted; see reason_not_fitted for each."
        ),
    )

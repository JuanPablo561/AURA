# Insulated slab heat diffusion

The API evolves an initial temperature profile for a homogeneous slab. The diffusivity
is constant and both ends are insulated. This is a numerical simulation of an inert
medium with one spatial dimension.

## Reproduce

Use **Simulation** in the web workspace or send this authenticated request.

```sh
curl -sS http://127.0.0.1:8000/api/v1/simulations/heat-diffusion \
  -H 'X-API-Key: YOUR_API_KEY' -H 'Content-Type: application/json' \
  --data '{
    "length": {"value": 10, "unit": "mm"},
    "diffusivity": {"value": 0.12, "unit": "mm^2/s"},
    "duration": {"value": 60, "unit": "s"},
    "initial_temperature": [310, 315, 300, 295],
    "temperature_unit": "K",
    "snapshots": 11
  }'
```

Temperatures are averages over 4 to 512 equal cells, ordered along the slab from
left to right. The API accepts K, degC and degF, and returns K. It emits 2 to 101
snapshots including the initial and final states. Length and duration must be at
least `1e-12` m and s respectively. The numerical domain accepts absolute temperatures
from `1e-6` to `100000` K and a Fourier number `diffusivity × duration / length²`
from `1e-12` to `1e6`. These bounds control the computation. Constant properties
must be justified for the intended material and temperature range.

## Method and checks

Cell-centred finite volumes discretise `∂T/∂t = α ∂²T/∂x²`. The exterior faces carry
zero heat flux. A discrete cosine transform diagonalises the resulting symmetric
Laplacian. Each mode is evolved by its exact exponential for the spatially discrete
system, so there is no timestep discretisation error. Spatial error depends on the
chosen grid and the initial profile.

The analytical test initialises cell averages from a cosine temperature mode and
compares the final profiles against its continuum decay. Doubling the resolution
from 16 to 32 and then to 64 cells reduces the maximum error by a factor of about
four at each refinement, consistent with second-order spatial convergence. The
observed maximum errors were 0.02349 K, 0.005900 K and 0.001477 K respectively. A second
test checks that an irregular initial profile conserves mean absolute temperature
and stays within the initial temperature extrema. For constant density, specific
heat and cell volume, the mean is proportional to total thermal energy.

```sh
python -m pytest tests/scientific/test_heat_diffusion.py tests/integration/test_simulation_api.py
```

The response provides model assumptions, library versions and the energy check for
the actual run. Uncertainty estimates, experimental validation, general geometry,
heat sources, additional boundary conditions and solver import remain open.

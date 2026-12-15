# Fit and optics maths

## Fits and tolerances

An opening has to fit the largest mating part even when the print comes out at its smallest. It also has to hold the smallest mating part without too much play when the print comes out at its largest. The minimum clearance is the smallest finished opening minus the largest part. The maximum clearance uses the largest opening and the smallest part. Both are full-dimension gaps. A centred part has half that amount on each side.

`calculate/fit` keeps each contributing minimum and maximum and carries its confidence label. Add material or stack thicknesses, subtract seat offsets, and give a shared error one signed contribution so it cancels where appropriate. Acceptance uses worst-case bounds. A published nominal needs actual min/max or a project measurement before it can gate a fit. The calibration coupon supplies a model for how a drawn opening prints. The measured profile describes the coupon. Its residual bounds for future prints are estimates.

Save the following as `fit-args.json` and run `python scripts/hardware_agent.py call calculate/fit --args-file fit-args.json` with the default printer profile.

```json
{
  "mating": {"sheet":"knight-optical-bae2507","path":"mechanical.thickness"},
  "kind": "slot-for-plate",
  "play_limit": 0.8
}
```

The sheet bounds the plate at 2.75–3.25 mm. The tool draws a 4.07035 mm slot and predicts 0.10000–1.64070 mm finished clearance. The tight end passes its 0.1 mm floor. The loose end exceeds the illustrative 0.8 mm play limit, so the result is **FAIL, ESTIMATED**. Print and measure the coupon in the same orientation and process, then rerun the calculation with the saved project profile.

## Follow the light

Start at the lit pixels. Light crosses the curved front and back faces of the lens. It reflects off the **front coating** of the splitter and travels to the pupil. Light from the room takes a different route. It crosses both faces of the glass plate to reach the eye.

**Worked glasses example.** At the trial carriage setting of 33.25 mm, the image appears about 1.98 m from the pupil. That looks close to the 2 m target. But the allowed build errors move the focus beyond the chosen limits. The fixed setting gets **FAIL, ESTIMATED**. The example rail has enough travel to tune focus. The corner rays also show why the builder needs to check more than a word in the middle of the screen.

The numbers below come from running `glasses_fixture()` in `tests/test_optics.py`. It quotes these **fixture values** from the BOM research report for OptoSigma SLB-25B-35P at 546.1 nm. The two radii are +36.33 and −36.33 mm. The glass index is 1.519. Centre thickness is 6.4 ±0.15 mm. Catalogue effective focal length is 36.1 mm ±1%. The nominal clear diameter is 22.5 mm. The panel fixture uses a 21.744 × 10.864 mm lit area. The assumed splitter opening is 22.5 × 13.5 mm in the face of the plate. Clearance left by the actual jaws, the fitted gaps, the pupil position and the usable rail stops need measurements. [Lens catalogue, pp. 1 and 3](https://static.optosigma.com/cn/page_pdf/W3057.pdf) · [OLED drawing, p. 7](https://cdn-shop.adafruit.com/datasheets/UG-2864HSWEG01.pdf#page=7)

### Where to measure

Use millimetres. The front vertex **V1** is where the incoming optical axis touches the glass. The back vertex is **V2**. The carriage reading is the emitting-plane distance to the *nominal* V1. A positive seat offset moves the whole lens towards the splitter. That increases the screen gap and shortens the gap after the lens. Measure each contribution once.

For focus, imagine unfolding the reflection into a straight line. **H1** and **H2** are the two reference planes for the lens equation. Positive image distance follows the light. A negative image distance places the virtual image on the screen side. For the ray drawing, keep the fold. Light travels along +Z to the splitter and along +X to the eye. Y is up.

### Find the two focus planes

Give a radius a positive sign if its centre of curvature is downstream of its vertex. Let `n` be the glass index and `t` its centre thickness. Use the index at the display wavelength. These equations assume air on both sides. [TU Delft, *Geometrical Optics*, “The Thick Lens”](https://interactivetextbooks.tudelft.nl/tn2421/content/Chap2_Geometrical_optics/GeometricalOptics_2022_01Clean.html)

| Calculation | Formula | Fixture result |
|---|---|---|
| Effective focal length | `p1=(n−1)/R1`, `p2=(1−n)/R2`, `f=1/(p1+p2−t·p1·p2/n)` | 36.0860 mm |
| First principal plane | `h1=H1−V1=f·t·p2/n` | 2.1720 mm after V1 |
| Second principal plane | `h2=V2−H2=f·t·p1/n` | 2.1720 mm before V2 |
| Back focal length | `BFL=f−h2` | 33.9140 mm after V2 |

For a thin lens the two planes coincide with the lens. Running `thin_fixture()` with only a 40 mm focal length puts the image at infinity when the gap is 40 mm. The eye vergence is 0 D. Exact surface-ray checks still need the two radii, thickness and index.

### Find the image the pupil sees

The example has a 35.6 mm trial gap from nominal V2 to the front coating and 15 mm of eye relief from the axial fold to the pupil plane. Seat offset is nominally zero. A dioptre (D) means reciprocal metres. Diverging light has **negative optical vergence**. The positive value below is the focus demand for that same light.

| Calculation | Formula | Fixture result |
|---|---|---|
| Screen to H1, then H2 to pupil | `s=carriage+seat+h1`, `e=gap−seat+h2+relief` | 35.4220 and 52.7720 mm |
| Focus at H2 | `A=1000·(f−s)/(s·f)`, `s′=−1000/A` | +0.51946 D demand, image −1925.08 mm from H2 |
| Focus at the eye | `Ae=A/(1+e·A/1000)`, optical vergence `L=−Ae`, image distance `1000/L` | +0.50560 D demand, −0.50560 D vergence, image −1977.85 mm from the eye |
| Apparent image dimensions | `m=−s′/s`, multiply each active dimension by `abs(m)` | 54.35×, or 1181.72 × 590.43 mm at that virtual distance |
| Unclipped field of view | `b=abs(s·(1+e·A/1000))`, full angle `2·atan(active/(2b))` for each axis | 33.266° wide × 16.979° high |
| Small-angle angular magnification | `250/b`, relative to the same display viewed from 250 mm | 6.869× |

These are first-order image sizes for the centred pupil. The finite-angle ray trace below tests whether light can reach it. At infinity, use the field angle to describe the image size. [OpenStax, *The Simple Magnifier*](https://openstax.org/books/university-physics-volume-3/pages/2-7-the-simple-magnifier)

### Convert the focus requirement to carriage travel

Choose the target and acceptance limits **at the pupil**. This example uses an assumed **0.25 to 0.75 D**, centred on 0.50 D. It adopts the width of the demonstration window in §5 of the fit research report and applies it at the eye. The function requires explicit limits. A viewer or project can choose a different window.

| Question | Calculation | Fixture result |
|---|---|---|
| Where should the carriage sit? | For target distance `T`, use `D=1000/T`. At infinity use zero. Set `C(D)=1/(1/f+D/(1000−e·D))−h1−seat`. | 1 m → 32.5897 mm, 2 m → 33.2574 mm, infinity → 33.9140 mm |
| How far can it move from the nominal 2 m setting? | Evaluate `C` at both acceptance limits. Subtract `C(0.50)` for signed errors. | 32.9250–33.5871 mm, or −0.3324/+0.3297 mm |
| What happens at one fixed setting? | Bound the lens formula over the input intervals. Include the catalogue EFL interval. Compute the smallest demand from `f_min,s_max,e_max` and the largest from `f_max,s_min,e_min`. | EFL 35.739–36.461 mm. Each plane offset 2.1007–2.2460 mm. With ±0.10 mm fit and ±0.10 mm seat error, `s` spans 35.1507–35.6960 mm and `e` spans 52.6007–52.9460 mm. Eye demand 0.0336–0.9702 D. Fixed focus **FAIL**. |
| What rail covers the target? | Bound `C(D)−fit_error` across lens, seat and eye limits. Travel equals upper minus lower command. Use the usable stops after washers and feet are in place. | 32.6488–33.8902 mm, or 1.2414 mm travel. Assumed 32–35 mm stops cover it. The fixed reading is 1.25 mm from its nearer stop. |
| Can every allowed assembly reach some acceptable focus? | For each tolerance combination, the allowed command runs from `C(D_high)−fit_error` to `C(D_low)−fit_error`. Compare the smallest upper command with the low stop, and the high stop with the largest lower command. | Stop margins +0.9723 and +1.4490 mm. Both are positive. |

Use worst-case bounds from the fit chain. Include backlash or locking shift there if measured. The calculation encloses independent intervals. Correlated dimensions can make the reported rail range wider. A focus interval crossing infinity stays finite in dioptres. An image crossing the pupil itself creates a pole and gives an unresolved focus result.

### Find where a ray stops

The exact trace uses the centre and four corners of the lit area. It tests the centre and distinct corners of the eye box. Each eye position gets a circular pupil. Two sets of rays answer different questions.

- **Lens-stop rays** leave each screen point through the centre or one of four rim points of the lens opening. Their losses show where light goes.
- **Pupil-target rays** leave the same screen points. The solver varies their entrance point until each ray hits the centre or one of four rim points of the required pupil. These samples determine the pupil clipping verdict. If the solver cannot find a ray, it reports **UNKNOWN**.

For each launch point, the first surface height is `z=V1.z+(ρ²/R1)/(1+sqrt(1−(ρ/R1)²))`. Here `ρ` is distance from the axis. The next surface hit is the forward solution of `|p+k·d−centre|²=R2²` on the cap at V2. Snell's law gives `n_in·sin(i)=n_out·sin(r)`. The code applies it to the full three-dimensional direction at each hit. The centre-pixel ray aimed at the right pupil rim hits the first face at **(1.8412, 0, 0.0467) mm** and the second at **(1.9607, 0, 6.3471) mm**. Its angles to the local normal change from **6.070° to 3.992°**, then from **2.007° to 3.049°**.

For a plane through `C` with unit normal `N`, the hit is `p+k·d` with `k=(C−p)·N/(d·N)`. Reflection changes the direction to `d−2(d·N)N`. The axial example hits **(0, 0, 42) mm**, turns from +Z to +X and reaches **(15, 0, 42) mm**. At a circular opening, margin is clear radius minus the ray's radius. At the splitter, measure distance to the clear rectangle in the tilted face. Inside is positive. Outside is negative. The lens-centre ray from the lower-left pixel corner misses the splitter opening by **13.5716 mm**. Its polyline ends there.

For light from the room, `r=asin(sin(45°)/n_plate)`. Lateral shift is `t_plate·sin(45°−r)/cos(r)`, measured perpendicular to the incoming beam. With an assumed index of 1.52 and nominal thickness 3 mm, the internal angle is **27.7233°** and the shift is **1.0065 mm**. The incoming and outgoing lines are parallel. The reflected display branch stays on the front face. [Edmund Optics, *Beam Displacement Calculator*](https://www.edmundoptics.co.uk/knowledge-center/tech-tools/beam-displacement-calculator/)

Count each sample once. In the glasses fixture, 120 of 125 lens-stop rays clip or miss the pupil, a fraction of **0.96**. For the separately aimed pupil samples, 25 pass and 100 are unresolved. The pupil vignetting fraction is therefore **unknown**, bounded by **0 to 0.80**. These fractions describe the sampled geometry. They do not estimate brightness. A sampled PASS covers the named field and eye positions at nominal geometry. Continuous eye-box coverage, optical tolerances on clipping, image sharpness, frame obstructions and coating losses need their own evidence.

### Run the check again

From the repository root, run the tests, print the worked case and inspect a ray. Edit the copied config in the Python command to try a measured gap, a new target or a different pupil. Each formula row names its inputs. The full output keeps the input source and confidence label.

```sh
python -m unittest tests.test_optics
python -c "from tests.test_optics import glasses_fixture; from scripts.optics import calculate/display; r=calculate/display(glasses_fixture()); print(r['verdict'], r['label']); print(*r['formulas'], sep='\n')"
python -c "from tests.test_optics import glasses_fixture; from scripts.optics import calculate/display; print(calculate/display(glasses_fixture())['rays'][0])"
```

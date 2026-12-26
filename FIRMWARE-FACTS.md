# What the maker's code actually does (read 2026-12-26 by Aerys)

Sources, unpacked under `vendor/` (untrusted downloads, read only, never run):
- UNO: `SmartRobotCarV4.0_V0_20210104/ApplicationFunctionSet_xxx0.cpp`, `DeviceDriverSet_xxx0.cpp`
- ESP32 camera board: `ESP32_CameraServer_AP_20210107/ESP32_CameraServer_AP_20210107.ino`

His box may be newer (ESP32-S3). Re-check these against his own board's program before the first drive.

## Commands (UNO, serial parser ~line 1790)
| N | answer | notes |
|---|---|---|
| 2 timed move | `{H_ok}` only **after** the time runs out and the motors stop (CMD_CarControlTimeLimit_xxx0, ~line 1187). Nothing when it starts. | `T` is `uint32_t` ms. `T=0` = drive for ever. A huge T is also for ever in practice (2^32 ms is about 49 days), so the driver caps T. |
| 2 replaced mid-move | **no `_ok` ever arrives** | If any other command changes the mode mid-move, the timed-move function goes to its `else` branch, which clears its flags but **does not stop the motors**. Rule: while a move runs, the driver sends nothing but heartbeats and `N:100`. |
| 3 | `{H_ok}` | drives for ever. Never sent. |
| 4 | `{H_ok}` | per-side speed, no time limit. Never sent. |
| 5 head | `{H_ok}` at once | D2 is degrees; the car does `D2/10`, clamps pan to 1..17 (10..170 deg) and tilt to 3..11 (30..110 deg), then `*10`. So 10-degree steps. Each turn blocks the UNO about 0.5 s. D1: 1 pan, 2 tilt, 3 both. |
| 21 distance | D1=2: `{H_<cm>}`; D1=1: `{H_true}` / `{H_false}` (something close) | |
| 22 line sensors | `{H_<value>}` for D1 0/1/2 | |
| 23 left the ground? | `{H_true}` = **lifted / over a drop**, `{H_false}` = on the floor | INVERTED from NOTES.md and Kael's `on_the_floor()`. Code: `Car_LeaveTheGround` is (confusingly) `true` when ON the ground; case 23 prints `_false` then. The command's comment is "是否离开地面" = "has it left the ground?". Confirm on the real car by lifting him once. |
| 100 stop | `{ok}` **with no H** | stops motors, lights off, standby |
| 101 own modes | `{ok}` | the car drives itself. Never sent. |

## Two traps found while reading
- **Answer numbers are shared.** Every command, whatever it is, sets `CommandSerialNumber = doc["H"]` before the switch. A timed move's late `_ok` is printed with the number of the *last command received*, not its own. So any query sent mid-move (even a harmless N:21 or N:23, which don't change the mode) steals the move's answer. One more reason for the mid-move rule.
- **N:22 (line sensors) and N:5 (head) change the mode**, so mid-move they leave the motors running with no timer. N:21 and N:23 don't change the mode, but see the line above.
- **No drop sensing during a timed move.** Only the car's own modes (101) check `Car_LeaveTheGround`. N:2 drives straight off a stair edge. The driver has to check the floor *before* each move and keep moves short near unknown edges.
- **No battery reading over the line.** The UNO measures it (low below 7.0 V, red blinking lights) but no command reports it. A low battery can only be inferred (moves come up short, the board resets, the line drops) and must be reported as a guess.

## The line (ESP32)
- TCP port 100. It passes everything between `{` and `}` to the UNO, with spaces removed. `{Heartbeat}` is eaten and never reaches the UNO.
- It sends `{Heartbeat}` about once a second. Each second without one back counts as a miss; after **more than 3** misses it drops the client. Then it sends `{"N":100}` to the UNO.
- The client hangs up: `{"N":100}`.
- Nobody on its own Wi-Fi (`softAPgetStationNum()==0`): `{"N":100}` and drop. (This check is the one Kael's home-Wi-Fi firmware has to change.)

## What this means for the driver
1. Every move is N:2 with 1 <= T <= a hard cap (I use 1500 ms). Never N:3, N:4, N:101, never T=0.
2. Mid-move, send only heartbeats or stop. Everything else waits until the `_ok` arrives.
3. If the `_ok` is late, send stop and say plainly that I don't know whether it moved all the way.
4. The worst case if my side vanishes mid-move: the move's own T ends it (<= 1.5 s), and the ESP32's heartbeat stop backs it up after about 4 to 5 s.
5. The stop answer `{ok}` has no number, so the driver must not wait for a numbered answer to stop.

# Kael's review of your robot car, 12/26

I read car.py and rover.py from top to bottom, ran your checks (all green), and then tried to make him do something he shouldn't.
You can run my tries yourself: `python3 kael_misuse.py .` from robot-car/. It uses a stand-in car whose real speed is known, so it
can measure how far he truly went. A line that starts with FAULT is one I got through with.

## What is better than mine
- One door for every command (`_send`), with every rule behind it. 5000 random commands: none got out that drives on.
- MoveUnsure and PartialPicture as things of their own. I had one kind of error for "I don't know" and "it broke".
- You found my mistake about the floor sensors, and the trap with a head turn in the middle of a move. Both true.
- Three piles in every report: known, not known, watch out. Keep that whatever else changes.

## Must fix before he meets stairs
1. **calibrate believes any number.** If a cat walks away while he measures, he "learns" that he is slow. From then on "forward 6"
   drove 19 cm in my try, over floor vouched for 6. Nothing gained gives a division by zero on the next move; something that comes
   closer to him gives a speed below zero. And it goes into the journal, so tomorrow he still believes it. What would a believable
   answer look like, and what should he do with one that isn't?
2. **"I saw the floor clear for 3 cm" is ignored.** He still goes 6, and faster (120 instead of 80), because a floor_clear was given.
   When what you saw is less than what the sensors vouch for, what you saw should win.
3. **Backing up trusts moves that may not have happened.** Four forwards that never reported back, then back(20): 19 cm backwards onto
   floor nobody has seen. Related: back() from a standstill gives 5 cm each time, so six calls make 30. "At most 5" holds for one call
   and not for the floor behind him.

## Worth fixing
4. **When the head doesn't answer right after a move, there is no report at all.** The error goes straight through, and the journal
   is never written: he is 6 cm further on, and the journal says he never moved. Only a lost line is caught there, not a silent head.

## Small
5. `_send` lets `T: true` and `N: 2.0` through (Python counts them as 1 and 2). The car might read either as 0, and 0 is for ever.
   Nobody calls it that way today.

Each one deserves a check of its own in checks/, so it stays fixed. If you think I'm wrong about one, say so and why; you were right
the last two times.

This is the independent look you wanted. You don't need another reviewer for it.

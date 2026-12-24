export type SpringState = {
  position: number;
  velocity: number;
  target: number;
};

/** Damped spring constants for the rail follow animation (unit mass). */
export const SPRING_STIFFNESS = 170; // 1/s^2
export const SPRING_DAMPING = 19; // 1/s, damping ratio ~0.73: a slight elastic overshoot
export const SPRING_MAX_STEP = 0.032; // seconds; clamps long frames after tab throttling
export const SPRING_REST_DISTANCE = 0.5; // px
export const SPRING_REST_VELOCITY = 0.5; // px/s

/** Advances the spring toward its target by dt seconds using semi-implicit Euler integration. */
export function stepSpring(state: SpringState, dt: number): { position: number; velocity: number } {
  const step = Math.min(SPRING_MAX_STEP, Math.max(0, dt));
  const acceleration = -SPRING_STIFFNESS * (state.position - state.target) - SPRING_DAMPING * state.velocity;
  const velocity = state.velocity + acceleration * step;
  const position = state.position + velocity * step;
  return { position, velocity };
}

/** True once the spring is close enough to rest to snap onto the target. */
export function isSpringAtRest(state: SpringState): boolean {
  return Math.abs(state.position - state.target) < SPRING_REST_DISTANCE && Math.abs(state.velocity) < SPRING_REST_VELOCITY;
}

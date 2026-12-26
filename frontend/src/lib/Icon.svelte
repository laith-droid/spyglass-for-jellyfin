<script lang="ts" module>
  // One line-icon set (24x24, 1.75 stroke, round caps), drawn for Spyglass. design/docs section 7.
  export const ICONS = {
    user: 'M12 12a4.5 4.5 0 1 0 0-9 4.5 4.5 0 1 0 0 9 M4 21a8 6 0 0 1 16 0',
    lock: 'M7 10V8a5 5 0 0 1 10 0v2 M7 10h10q3 0 3 3v5q0 3-3 3H7q-3 0-3-3v-5q0-3 3-3 M12 14v3',
    spyglass:
      'M9 8l9.5-5 3.5 6.6-9.5 5z M9.6 9.3l-7 3.7 2.2 4.1 7-3.7 M16 4.4l3.4 6.4 M11 14l-3 7 M11 14l5 7',
    porthole:
      'M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18z M12 6.5a5.5 5.5 0 1 1 0 11 5.5 5.5 0 0 1 0-11z M7 13.2c1.6-1 3.4-1 5 0s3.4 1 5 0',
    flare:
      'M12 21v-9 M9.5 21h5 M12 3v1.5 M12 8.5V10 M8.5 6.25H10 M14 6.25h1.5 M9.5 3.75l1 1 M13.5 7.75l1 1 M9.5 8.75l1-1 M13.5 4.75l1-1',
    log: 'M3 5h6a3 3 0 0 1 3 3v12a2.5 2.5 0 0 0-2.5-2.5H3z M21 5h-6a3 3 0 0 0-3 3v12a2.5 2.5 0 0 1 2.5-2.5H21z',
    wheel:
      'M12 5a7 7 0 1 1 0 14 7 7 0 0 1 0-14z M12 9.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5z M12 2v7.5 M12 14.5V22 M2 12h7.5 M14.5 12H22 M4.9 4.9l5.3 5.3 M13.8 13.8l5.3 5.3 M19.1 4.9l-5.3 5.3 M10.2 13.8l-5.3 5.3',
    // Deck planks: a rounded deck with three rows of boards and staggered joints.
    deck: 'M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z M3 9.5h18 M3 14h18 M9 5v4.5 M15 9.5V14 M8 14v5',
    home: 'M3 11.5L12 4l9 7.5 M5.5 10v10h13V10 M10 20v-5.5h4V20',
    back: 'M15 5l-7 7 7 7',
    close: 'M6 6l12 12 M18 6L6 18',
    anchor: 'M12 4a2 2 0 1 1 0 4 2 2 0 0 1 0-4z M12 8v13 M8 11h8 M4 14c0 4 4 7 8 7s8-3 8-7',
    sail: 'M3 15.5h18l-3.5 5h-11z M12 3v12.5 M9 6l-5 6.5h5z M12 3l7.5 9.5H12',
    play: 'M8 5.5v13l10.5-6.5z',
    check: 'M5 12.5l4.5 4.5L19 7.5',
    clock: 'M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16z M12 8v4.5l3 1.8',
  } as const;
  export type IconName = keyof typeof ICONS;
</script>

<script lang="ts">
  interface Props { name: IconName; size?: number; label?: string }
  let { name, size = 24, label }: Props = $props();
</script>

<svg
  viewBox="0 0 24 24"
  width={size}
  height={size}
  fill="none"
  stroke="currentColor"
  stroke-width="1.75"
  stroke-linecap="round"
  stroke-linejoin="round"
  role={label ? 'img' : undefined}
  aria-label={label}
  aria-hidden={label ? undefined : 'true'}
>
  <path d={ICONS[name]} />
</svg>

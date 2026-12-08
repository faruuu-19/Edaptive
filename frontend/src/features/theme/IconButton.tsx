"use client";

import type { ButtonHTMLAttributes } from 'react';
import { Icon, type IconName } from './icons';
import styles from './icon-button.module.css';

type Props = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> & {
  icon: IconName;
  /** Spoken name and the small word under the icon. Children who can't read yet still have the picture. */
  label: string;
  /** The one main action of the row: larger and filled. */
  primary?: boolean;
  /** For a switch such as the microphone: drawn filled while on. */
  on?: boolean;
  /** Hide the small word (the name is still read out). For tight corners such as the top bar. */
  bare?: boolean;
};

/** A round icon button with a short label underneath, for the class screen. */
export function IconButton({ icon, label, primary = false, on, bare = false, className = '', type = 'button', ...rest }: Props) {
  return <button type={type} {...rest} aria-label={label} title={label}
    aria-pressed={on === undefined ? undefined : on}
    className={`${styles.button} ${primary ? styles.primary : ''} ${on ? styles.on : ''} ${className}`}>
    <span className={styles.disc}><Icon name={icon} size={primary ? 28 : 24} /></span>
    {!bare && <span className={styles.label} aria-hidden="true">{label}</span>}
  </button>;
}

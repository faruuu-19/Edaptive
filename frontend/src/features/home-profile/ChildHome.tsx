"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { type Profile, signOut } from "@/lib/api";

import { Avatar } from "./Avatar";
import styles from "./home-profile.module.css";
import { BookIcon, FlaskIcon, MathsIcon, SwitchIcon } from "./icons";
import { Pip } from "@/features/theme";

const SUBJECTS = [
  { key: "math", Icon: MathsIcon, art: "var(--tomato-soft)", name: "Maths", tag: "numbers & patterns" },
  { key: "science", Icon: FlaskIcon, art: "var(--teal-soft)", name: "Science", tag: "wonder & discovery" },
  { key: "english", Icon: BookIcon, art: "var(--mustard-soft)", name: "English", tag: "stories & words" },
];

type Props = {
  profile: Profile;
  /** Each subject's line, e.g. today's lesson status. A subject without one says "Coming soon". */
  notes?: Partial<Record<string, ReactNode>>;
  /** Subjects that open somewhere when tapped. */
  hrefs?: Partial<Record<string, string>>;
  /** The subject of the next class, highlighted. */
  currentSubject?: string;
  aside?: ReactNode;
  /** Subject keys in today's class order; the cards follow it. Others keep the default order after them. */
  order?: string[];
};

export function ChildHome({ profile, notes = {}, hrefs = {}, currentSubject = "math", aside, order = [] }: Props) {
  const rank = (key: string) => (order.includes(key) ? order.indexOf(key) : order.length + SUBJECTS.findIndex(s => s.key === key));
  const subjects = [...SUBJECTS].sort((a, b) => rank(a.key) - rank(b.key));
  const router = useRouter();

  async function switchProfile() {
    await signOut();
    router.push("/");
  }

  return (
    <div className="stack ui-home" style={{ gap: 30 }}>
      <div className="row spread ui-hero-card">
        <div className={`${styles.hero} ui-hero-text`}>
          <Avatar name={profile.display_name} avatarKey={profile.avatar_key} size={80} />
          <div>
            <h1>Hi, <span className="ui-accent">{profile.display_name}!</span></h1>
            <div className={`${styles.grade} ui-grade`} style={{ marginTop: 4 }}>
              Grade {profile.grade}
            </div>
          </div>
        </div>
        <Pip className="ui-hero-pip" size={130} waving />
        <button className="btn" onClick={switchProfile}>
          <SwitchIcon /> Switch profile
        </button>
      </div>

      <div className="ui-home-main">
      <div className="ui-subjects-block">
      <h2 className="ui-section-title" style={{ fontWeight: 600 }}>Your <span className="ui-accent">subjects</span></h2>
      <div className={`${styles.subjects} ui-subjects`}>
        {subjects.map(({ key, Icon, art, name, tag }) => {
          const current = key === currentSubject;
          const href = hrefs[key];
          const className = `${styles.subject} ${current ? styles.subjectCurrent : ""} ui-subject ${current ? "ui-subject-current" : ""}`;
          const content = <>
            <div className={`${styles.subjectArt} ui-subject-art`} style={{ background: art }}>
              <Icon />
            </div>
            <span className={`${styles.subjectName} ui-subject-name`}>{name}</span>
            <span className="ui-subject-tag ui-playful-only">{tag}</span>
            <span className={`${styles.subjectNote} ui-subject-note`}>{notes[key] ?? "Coming soon"}</span>
            {href && <span className="ui-subject-go ui-playful-only" aria-hidden><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M7 17 17 7M8 7h9v9" /></svg></span>}
          </>;
          return href ? (
            <Link key={key} data-subject={key} className={`${className} ${styles.subjectLink}`} href={href}>
              {content}
            </Link>
          ) : <div key={key} data-subject={key} className={className}>{content}</div>;
        })}
      </div>
      </div>
      {aside && <div className="ui-home-aside">{aside}</div>}
      </div>
    </div>
  );
}

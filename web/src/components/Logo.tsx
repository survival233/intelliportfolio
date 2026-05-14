type LogoProps = {
  size?: number;
  rounded?: 'sm' | 'md';
  variant?: 'brand' | 'muted';
};

export default function Logo({ size = 32, rounded = 'md', variant = 'brand' }: LogoProps) {
  const bg = variant === 'brand' ? 'bg-brand' : 'bg-line-light';
  const radius = rounded === 'sm' ? 'rounded' : 'rounded-md';
  return (
    <div
      className={`flex items-center justify-center ${bg} ${radius}`}
      style={{ width: size, height: size }}
    >
      <svg
        viewBox="0 0 24 24"
        width={Math.round(size * 0.55)}
        height={Math.round(size * 0.55)}
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
      >
        <path
          d="M4 6.5C4 5.12 5.12 4 6.5 4h7.04c.88 0 1.7.46 2.15 1.22l4 6.75c.42.7.42 1.58 0 2.28l-4 6.75A2.5 2.5 0 0 1 13.55 22H6.5A2.5 2.5 0 0 1 4 19.5v-13Z"
          fill="#FFFFFF"
          fillOpacity={variant === 'brand' ? 1 : 0.7}
        />
      </svg>
    </div>
  );
}

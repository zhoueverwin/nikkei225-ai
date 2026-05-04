type Props = {
  title: string;
  subtitle?: string;
  icon?: string;
  right?: React.ReactNode;
};

export default function SectionHeader({ title, subtitle, icon, right }: Props) {
  return (
    <div className="flex items-center justify-between mb-3 mt-6 first:mt-0">
      <div className="flex items-center gap-2">
        <span className="w-0.5 h-4 bg-[#1A1A1A] rounded-full" />
        {icon && <span className="text-[13px]">{icon}</span>}
        <div>
          <div className="text-[12px] font-semibold text-text-primary leading-tight">{title}</div>
          {subtitle && <div className="text-[9px] text-text-muted leading-tight mt-0.5">{subtitle}</div>}
        </div>
      </div>
      {right && <div className="flex-shrink-0">{right}</div>}
    </div>
  );
}

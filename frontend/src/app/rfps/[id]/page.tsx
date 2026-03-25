import RFPDetailView from '@/components/dashboard/RFPDetailView';

interface Props {
  params: { id: string };
}

export default function RFPDetailPage({ params }: Props) {
  return <RFPDetailView rfpId={params.id} />;
}

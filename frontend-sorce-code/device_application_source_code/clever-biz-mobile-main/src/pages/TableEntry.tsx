import { useParams } from "react-router";
import TableLanding from "./TableLanding";

export default function TableEntry() {
  const { uuid } = useParams();
  return <TableLanding legacyDeviceId={uuid} />;
}

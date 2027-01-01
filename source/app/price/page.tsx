import {PhasePage} from "../site";
export default function Page(){return <PhasePage data={{
  "name": "PRICE",
  "title": "Check the price before you approve it.",
  "description": "Use a Quick Quote for a small job. For a project, review the detailed estimate and projected profit before approval. Keep tax separate when you compare revenue with costs.",
  "image": "/02-project-lifecycle-house-approved.png",
  "eyebrow": "WHAT TO REVIEW",
  "features": [
    {
      "title": "Materials",
      "text": "Check quantities and unit costs against supplier prices."
    },
    {
      "title": "Labour",
      "text": "Review the hours and labour costs behind the estimate."
    },
    {
      "title": "Profit already included",
      "text": "If a subcontract price includes your profit, separate it from the underlying cost before applying any additional margin."
    },
    {
      "title": "Check the calculation",
      "text": "For example, a $1,000 selling price before tax and $800 in direct costs leave $200 in gross profit. That is a 20% gross margin."
    }
  ]
}}/>}
